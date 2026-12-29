"""Robotiq gripper, through the Robotiq Grippers URCap on the robot.

The URCap listens on port 63352 for short text commands such as
`SET POS 128 SPE 255 FOR 50 GTO 1` and `GET POS`. This module talks to it on
its own thread, so a slow reply never holds up the servo loop. Commands wait
in a slot that keeps only the latest one, and the thread reads the gripper's
state about 20 times a second.

Moves reach these classes only through GripperGate in limits.py, which holds
them to the configured caps.

Units at this level are SI: speed in m/s and force in N. The opening is a
fraction, 0 open and 1 closed, since the stroke in metres depends on the
model and on calibration. The register mapping below is linear between
Robotiq's published ranges, and needs a hardware check.
"""

from __future__ import annotations

import logging
import socket
import threading
import time
from dataclasses import dataclass, replace
from typing import Callable

log = logging.getLogger(__name__)

URCAP_PORT = 63352
POLL_S = 0.05
RECONNECT_S = 2.0
REPLY_TIMEOUT_S = 1.0


@dataclass(frozen=True)
class GripperModel:
    name: str
    stroke: float  # m, fully open
    min_speed: float  # m/s, at register 0
    max_speed: float  # m/s, at register 255
    min_force: float  # N, at register 0
    max_force: float  # N, at register 255


# Robotiq's published figures. Only the 2F-140 is on the lab arms.
MODELS = {
    "2F-140": GripperModel("2F-140", 0.140, 0.030, 0.250, 10.0, 125.0),
    "2F-85": GripperModel("2F-85", 0.085, 0.020, 0.150, 20.0, 235.0),
}


@dataclass(frozen=True)
class GripperMove:
    closed: float  # 0 open, 1 closed
    speed: float  # m/s
    force: float  # N


@dataclass(frozen=True)
class GripperState:
    connected: bool = False  # the URCap's socket is open
    found: bool = False  # a gripper answers through it
    active: bool = False  # activated, so it takes moves
    moving: bool = False
    holding: bool = False  # the fingers stopped on an object
    closed: float = 0.0  # as reported, 0 open, 1 closed
    requested: float = 0.0  # the last opening asked for
    fault: int = 0
    text: str = "Not connected"


def describe(s: GripperState) -> str:
    if not s.connected:
        return s.text
    if not s.found:
        return "No gripper answers. URSim has none, so this is expected there."
    if s.fault:
        return f"Gripper fault {s.fault}. Check the gripper, then activate it again."
    if not s.active:
        return "Not activated. Activate it from the window or the pendant."
    if s.moving:
        return "Moving"
    if s.holding:
        return "Holding an object"
    return "Ready"


class GripperDevice:
    """What the bridge needs from a gripper. Call send_* only from GripperGate."""

    model: GripperModel

    def start(self) -> None: ...

    def close(self) -> None: ...

    def state(self) -> GripperState:
        raise NotImplementedError

    def send_move(self, move: GripperMove) -> None:
        raise NotImplementedError

    def send_hold(self) -> None:
        """Stop the fingers where they are. A grip on an object is kept."""
        raise NotImplementedError

    def send_activate(self) -> None:
        raise NotImplementedError


def to_registers(model: GripperModel, move: GripperMove) -> tuple[int, int, int]:
    """(POS, SPE, FOR), each 0 to 255."""

    def reg(v: float, lo: float, hi: float) -> int:
        return max(0, min(255, round((v - lo) / (hi - lo) * 255)))

    return (
        max(0, min(255, round(move.closed * 255))),
        reg(move.speed, model.min_speed, model.max_speed),
        reg(move.force, model.min_force, model.max_force),
    )


class RobotiqGripper(GripperDevice):
    def __init__(self, host: str, model: GripperModel, port: int = URCAP_PORT) -> None:
        self.model = model
        self._host = host
        self._port = port
        self._sock: socket.socket | None = None
        self._buf = b""
        self._lock = threading.Lock()
        self._pending: tuple[str, GripperMove | None] | None = None
        self._state = GripperState()
        self._quit = threading.Event()
        self._thread: threading.Thread | None = None

    def start(self) -> None:
        self._thread = threading.Thread(target=self._run, name="gripper", daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._quit.set()
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._drop("Closed")

    def state(self) -> GripperState:
        with self._lock:
            return self._state

    def send_move(self, move: GripperMove) -> None:
        with self._lock:
            self._pending = ("move", move)

    def send_hold(self) -> None:
        with self._lock:
            self._pending = ("hold", None)

    def send_activate(self) -> None:
        with self._lock:
            self._pending = ("activate", None)

    # The thread

    def _run(self) -> None:
        while not self._quit.is_set():
            try:
                if self._sock is None:
                    self._connect()
                with self._lock:
                    job, self._pending = self._pending, None
                if job is not None:
                    self._do(*job)
                self._poll()
            except OSError as e:
                self._drop(f"Lost the gripper connection: {e}")
                self._quit.wait(RECONNECT_S)
                continue
            self._quit.wait(POLL_S)

    def _connect(self) -> None:
        sock = socket.create_connection((self._host, self._port), timeout=REPLY_TIMEOUT_S)
        sock.settimeout(REPLY_TIMEOUT_S)
        self._sock, self._buf = sock, b""
        self._set(connected=True, text="Connected")
        log.info("Gripper URCap connected at %s:%d", self._host, self._port)

    def _drop(self, text: str) -> None:
        if self._sock is not None:
            try:
                self._sock.close()
            except OSError:
                pass
        self._sock = None
        self._set(connected=False, found=False, moving=False, text=text)

    def _set(self, **changes) -> None:
        with self._lock:
            self._state = replace(self._state, **changes)

    def _ask(self, line: str) -> str:
        """Send a line and return the reply.

        Replies end with a line ending, except "ack", which the URCap sends
        without one. Waiting for it would time out and drop the connection.
        """
        assert self._sock is not None
        self._sock.sendall(line.encode() + b"\n")
        while True:
            self._buf = self._buf.lstrip()  # in case a version does end "ack" with one
            if self._buf.startswith(b"ack"):
                self._buf = self._buf[3:]
                return "ack"
            if b"\n" in self._buf:
                reply, self._buf = self._buf.split(b"\n", 1)
                return reply.decode(errors="replace").strip()
            chunk = self._sock.recv(256)
            if not chunk:
                raise OSError("the URCap closed the connection")
            self._buf += chunk

    def _get(self, var: str) -> int | None:
        reply = self._ask(f"GET {var}")
        parts = reply.split()
        if len(parts) == 2 and parts[0] == var and parts[1].isdigit():
            return int(parts[1])
        return None  # "?" when no gripper answers, as in URSim

    def _poll(self) -> None:
        sta, gto, obj, pos, flt = (self._get(v) for v in ("STA", "GTO", "OBJ", "POS", "FLT"))
        if None in (sta, gto, obj, pos, flt):
            self._set(found=False, active=False, moving=False, holding=False)
            return
        self._set(
            found=True,
            active=sta == 3,
            moving=gto == 1 and obj == 0,  # OBJ is also 0 before the first move
            holding=obj in (1, 2),
            closed=pos / 255,  # type: ignore[operator]
            fault=flt,
        )

    def _do(self, job: str, move: GripperMove | None) -> None:
        s = self.state()
        if job == "move" and move is not None:
            if not (s.found and s.active):
                return
            pos, spe, force = to_registers(self.model, move)
            self._expect_ack(f"SET POS {pos} SPE {spe} FOR {force} GTO 1")
            self._set(requested=move.closed)
        elif job == "hold":
            # Only a move in progress needs stopping. Holding an object or
            # resting at a position, the gripper already stays put.
            if s.found and s.active and s.moving:
                pos = self._get("POS")
                if pos is not None:
                    self._expect_ack(f"SET POS {pos} GTO 1")
                    self._set(requested=pos / 255)
        elif job == "activate":
            if s.found:
                self._expect_ack("SET ACT 0")
                time.sleep(0.1)
                self._expect_ack("SET ACT 1")

    def _expect_ack(self, line: str) -> None:
        reply = self._ask(line)
        if reply != "ack":
            log.warning("Gripper did not acknowledge %r, replied %r", line, reply)


class FakeGripper(GripperDevice):
    """A gripper that moves at the commanded speed and can stop on an object.

    Set object_at to an opening (0 to 1) where closing fingers meet an object.
    Time comes from the clock passed in, so tests can step it.
    """

    def __init__(self, model: GripperModel, clock: Callable[[], float] = time.monotonic, *, active: bool = True) -> None:
        self.model = model
        self._clock = clock
        self.object_at: float | None = None
        self.active = active
        self.closed = 0.0
        self.moves: list[GripperMove] = []
        self.holds = 0
        self._goal = 0.0
        self._rate = 0.0
        self._t = clock()
        self._holding = False

    def _advance(self) -> None:
        now = self._clock()
        dt, self._t = max(0.0, now - self._t), now
        if self.closed == self._goal or self._holding:
            return
        step = self._rate * dt
        target = self._goal
        if self.object_at is not None and self._goal > self.closed and self._goal >= self.object_at >= self.closed:
            target = self.object_at
        if abs(target - self.closed) <= step:
            self.closed = target
            if target != self._goal:
                self._holding = True
        else:
            self.closed += step if target > self.closed else -step

    def state(self) -> GripperState:
        self._advance()
        moving = self.closed != self._goal and not self._holding
        return GripperState(True, True, self.active, moving, self._holding, self.closed, self._goal, 0, "")

    def send_move(self, move: GripperMove) -> None:
        self._advance()
        self.moves.append(move)
        if not self.active:
            return
        self._goal = move.closed
        self._rate = move.speed / self.model.stroke
        self._holding = False

    def send_hold(self) -> None:
        self._advance()
        self.holds += 1
        if not self._holding:
            self._goal = self.closed

    def send_activate(self) -> None:
        self.active = True
