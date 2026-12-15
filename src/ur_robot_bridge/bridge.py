"""The bridge core: one driver, one motion gate, follow mode, and the servo loop.

Message servers run on an asyncio thread and the servo loop on its own thread.
Both reach follow mode and the gate only through Bridge methods, which hold one
lock, so the two threads never interleave inside a motion step.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .config import Config
from .driver.base import RobotDriver
from .limits import MotionGate, MotionRefused
from .messages import (
    ClipPlay,
    ClipStop,
    Message,
    MessageError,
    Pose,
    Resume,
    Stop,
    Target,
    parse_command,
    state_message,
    status_message,
)
from .modes.follow import FollowMode, FollowState

log = logging.getLogger(__name__)

REPEAT_STATUS_AFTER_S = 1.0


class Bridge:
    def __init__(self, config: Config, driver: RobotDriver, clock: Callable[[], float] = time.monotonic) -> None:
        self.config = config
        self._driver = driver
        self._clock = clock
        self._lock = threading.RLock()
        self.gate = MotionGate(driver, config)
        self.follow = FollowMode(self.gate, config)
        self._loop: ServoLoop | None = None
        self._status = _StatusTracker(clock)
        self.messages_in = 0
        self.message_errors = 0

    # Lifecycle

    def start(self, *, run_loop: bool = True) -> None:
        """Connect to the robot and start the servo loop."""
        with self._lock:
            self.gate.connect()
        if run_loop:
            self._loop = ServoLoop(self, self.config.servo.dt)
            self._loop.start()

    def shutdown(self) -> None:
        """Stop motion first, then the servo loop, then disconnect."""
        with self._lock:
            self.follow.stop("Bridge shutting down")
        if self._loop is not None:
            self._loop.stop()
            self._loop = None
        with self._lock:
            self.gate.shutdown()

    # Messages

    def handle(self, msg: Message) -> Message | None:
        """Act on one incoming message. Returns a reply for the sender, or None."""
        self.messages_in += 1
        try:
            cmd = parse_command(msg)
        except MessageError as e:
            self.message_errors += 1
            return status_message(f"Error: {e}")

        with self._lock:
            match cmd:
                case Target(normalized):
                    point = self.follow.workspace.from_normalized(normalized)
                    self.follow.on_target(point, self._clock())
                    return None
                case Stop():
                    self.follow.stop("Stop message")
                    return status_message("Stopped. Send /resume to continue.")
                case Resume():
                    return self._resume()
                case ClipStop():
                    return status_message("No clip is playing")
                case Pose() | ClipPlay():
                    return status_message("Error: named poses and clips are not available yet")
        return None

    def stop(self, reason: str = "Stop button") -> None:
        with self._lock:
            self.follow.stop(reason)

    def resume(self) -> Message:
        with self._lock:
            return self._resume()

    def tune_filter(self, min_cutoff: float, beta: float) -> None:
        """Change the target filter while running. Not saved to the config.

        The filter only smooths targets. Every setpoint still passes the limits.
        """
        for name, value, lo, hi in (("min_cutoff", min_cutoff, *FILTER_RANGES["min_cutoff"]), ("beta", beta, *FILTER_RANGES["beta"])):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not lo <= value <= hi:
                raise ValueError(f"{name} must be a number from {lo} to {hi}")
        with self._lock:
            self.follow.filter.tune(float(min_cutoff), float(beta))
        log.info("Filter set to min_cutoff %.3g, beta %.3g", min_cutoff, beta)

    def _resume(self) -> Message:
        try:
            self.follow.resume()
        except MotionRefused as e:
            return status_message(f"Cannot resume: {e}")
        return status_message("Resumed")

    # Servo loop

    def tick(self) -> None:
        with self._lock:
            self.follow.tick(self._clock())
            self.gate.keepalive()

    def fault(self, error: BaseException) -> None:
        """Something failed in the servo loop. Stop first, then report."""
        with self._lock:
            self.follow.stop(f"Internal error: {error}")
        log.exception("Servo loop error, motion stopped", exc_info=error)

    # State out

    def snapshot(self) -> dict[str, Any]:
        with self._lock:
            robot = self._driver.state()
            position = None
            normalized = None
            if robot.connected:
                try:
                    position = self.gate.actual_position()
                    normalized = self.follow.workspace.to_normalized(position)
                except Exception:
                    pass
            stats = self.follow.stats
            loop = self._loop
            return {
                "robot": {
                    "name": self.config.robot.name,
                    "target": self.config.robot.target,
                    "address": self.config.robot.address,
                    "fake": self._driver.__class__.__name__ == "FakeDriver",
                    "connected": robot.connected,
                    "robot_mode": robot.robot_mode,
                    "safety_status": robot.safety_status,
                },
                "mode": self.mode,
                "status_text": self._status_text(),
                "busy": self.follow.state is FollowState.APPROACH,
                "workspace": {"min": list(self.config.limits.box_min), "max": list(self.config.limits.box_max)},
                "position": position,
                "normalized": normalized,
                "latched": self.gate.latched,
                "latch_reason": self.gate.latch_reason,
                "stop_count": self.gate.stop_count,
                "last_stop_reason": self.gate.last_stop_reason,
                "targets": {
                    "accepted": stats.accepted,
                    "rejected": stats.rejected,
                    "clamped": stats.clamped,
                    "ignored": stats.ignored,
                    "last_reject_reason": stats.last_reject_reason,
                },
                "messages": {"received": self.messages_in, "errors": self.message_errors},
                "servo": {
                    "rate_hz": self.config.servo.rate_hz,
                    "late_ticks": loop.late_ticks if loop else 0,
                    "running": bool(loop and loop.is_alive()),
                },
                "filter": dict(zip(("min_cutoff", "beta", "d_cutoff"), self.follow.filter.settings)),
                "warnings": list(self.config.warnings),
            }

    def _status_text(self) -> str:
        if self.gate.latched:
            return f"Stopped: {self.gate.latch_reason}"
        return _MODE_TEXT.get(self.mode, self.mode)

    @property
    def mode(self) -> str:
        return "stopped" if self.gate.latched else self.follow.state.value

    def state_message(self, snap: dict[str, Any] | None = None) -> Message | None:
        snap = snap or self.snapshot()
        if snap["normalized"] is None:
            return None
        return state_message(snap["normalized"], snap["mode"], snap["busy"])

    def status_updates(self, snap: dict[str, Any] | None = None) -> list[Message]:
        """Status messages for anything that changed since the last call."""
        return [status_message(t) for t in self._status.update(snap or self.snapshot())]


class ServoLoop(threading.Thread):
    """Calls Bridge.tick once per servo period."""

    def __init__(self, bridge: Bridge, period: float) -> None:
        super().__init__(name="servo-loop", daemon=True)
        self._bridge = bridge
        self._period = period
        self._stopping = threading.Event()
        self.late_ticks = 0

    def run(self) -> None:
        next_t = time.monotonic()
        while not self._stopping.is_set():
            try:
                self._bridge.tick()
            except Exception as e:  # Stopping wins: never let the loop die moving.
                self._bridge.fault(e)
            next_t += self._period
            delay = next_t - time.monotonic()
            if delay > 0:
                self._stopping.wait(delay)
            elif delay < -self._period:
                self.late_ticks += 1
                next_t = time.monotonic()

    def stop(self) -> None:
        self._stopping.set()
        self.join(timeout=2.0)


@dataclass
class _StatusTracker:
    clock: Callable[[], float]
    mode: str = ""
    stop_count: int = 0
    rejected: int = 0
    clamped: int = 0
    last_sent: dict[str, float] = field(default_factory=dict)

    def update(self, snap: dict[str, Any]) -> list[str]:
        out: list[str] = []
        if snap["stop_count"] != self.stop_count:
            self.stop_count = snap["stop_count"]
            if not snap["latched"]:
                out.append(f"Paused: {snap['last_stop_reason']}")
        if snap["mode"] != self.mode:
            self.mode = snap["mode"]
            out.append(_MODE_TEXT.get(self.mode, self.mode) if self.mode != "stopped" else f"Stopped: {snap['latch_reason']}")
        t = snap["targets"]
        if t["rejected"] != self.rejected:
            self.rejected = t["rejected"]
            out += self._throttled(f"Rejected: {t['last_reject_reason']}", "rejected")
        if t["clamped"] != self.clamped:
            self.clamped = t["clamped"]
            out += self._throttled("Target clamped to the workspace box", "clamped")
        return out

    def _throttled(self, text: str, key: str) -> list[str]:
        now = self.clock()
        if now - self.last_sent.get(key, -1e9) < REPEAT_STATUS_AFTER_S:
            return []
        self.last_sent[key] = now
        return [text]


# Ranges the window's sliders offer. Wider values are still allowed in the config.
FILTER_RANGES = {"min_cutoff": (0.05, 10.0), "beta": (0.0, 10.0)}

_MODE_TEXT = {
    "idle": "Idle, waiting for targets",
    "approach": "Moving slowly to the first target",
    "follow": "Following",
}
