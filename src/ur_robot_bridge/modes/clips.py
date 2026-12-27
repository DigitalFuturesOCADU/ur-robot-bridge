"""Recording and playing clips.

Recorder samples the arm's joint positions and TCP pose while a person guides
it in freedrive, or while senders move it in follow mode. It only reads.

ClipPlayer plays a saved clip or pose. Getting ready happens on a worker
thread: wait for the arm to be still, load and check the clip, and plan every
setpoint of a slow joint move to the clip's start and of the clip itself. The
servo loop then sends one planned setpoint per tick through the motion gate,
which checks each one again.

preview_clip makes the same plan from where the arm is, for the window to draw,
and sends nothing to the robot.
"""

from __future__ import annotations

import logging
import threading
import time
from dataclasses import dataclass, field
from enum import Enum
from typing import Callable

from .. import kinematics
from ..clips import RECORD_RATE_HZ, Clip, ClipError, ClipStore, check_clip, check_name, now_text, plan_approach, plan_play, trim_still
from ..config import Config
from ..driver.base import Joints6, Pose6
from ..limits import SETTLE_S, MotionGate, MotionRefused
from ..rotation import matrix
from ..vec import dist

log = logging.getLogger(__name__)

STILL_RAD_PER_S = 0.01  # joints slower than this count as still
STILL_FOR_S = 0.15
SETTLE_TIMEOUT_S = 5.0
START_DRIFT_RAD = 1e-3  # the arm may drift this far while a plan is made
PATH_POINTS = 300  # most points of the planned tool path sent to the window
PREVIEW_FRAMES = 400  # most arm poses in a preview
PREVIEW_FPS = 25.0


# Recording


@dataclass
class Recording:
    name: str
    freedrive: bool
    replace: bool
    every: int  # sample once per this many servo ticks
    rate_hz: float
    q: list[Joints6] = field(default_factory=list)
    pose: list[Pose6] = field(default_factory=list)
    ticks: int = 0
    full: bool = False
    left_box_at: float | None = None


class Recorder:
    def __init__(self, gate: MotionGate, config: Config, store: ClipStore) -> None:
        self._gate = gate
        self._config = config
        self._store = store
        self.current: Recording | None = None

    @property
    def active(self) -> bool:
        return self.current is not None

    def start(self, name: str, *, freedrive: bool, replace: bool) -> str:
        """Start recording. With freedrive, the arm can be guided by hand."""
        if self.current is not None:
            raise ClipError("Already recording. Save or discard first.")
        name = check_name(name)
        if self._store.exists(name) and not replace:
            raise ClipError(f'There is already a clip or pose named "{name}". Pick another name, or tick Replace.')
        self._gate.actual_joints()  # fails early if the robot is not there
        if freedrive:
            try:
                self._gate.set_freedrive(True)
            except MotionRefused as e:
                raise ClipError(str(e)) from None
        servo_hz = self._config.servo.rate_hz
        every = max(1, round(servo_hz / RECORD_RATE_HZ))
        self.current = Recording(name, freedrive, replace, every, servo_hz / every)
        how = "Guide the arm by hand" if freedrive else "Move the arm with targets"
        return f'Recording "{name}". {how}, then save.'

    def tick(self) -> None:
        rec = self.current
        if rec is None or rec.full:
            return
        if rec.freedrive and not self._gate.freedrive_on:
            return  # freedrive was ended by a stop; Bridge discards the recording
        rec.ticks += 1
        if (rec.ticks - 1) % rec.every:
            return
        try:
            q = self._gate.actual_joints()
            pose = self._gate.actual_pose()
        except Exception as e:
            log.warning("Recording sample failed: %s", e)
            return
        rec.q.append(q)
        rec.pose.append(pose)  # type: ignore[arg-type]
        if rec.left_box_at is None and not self._gate.workspace.contains(pose[:3], tol=1e-3):
            rec.left_box_at = (len(rec.q) - 1) / rec.rate_hz
        if (len(rec.q) - 1) / rec.rate_hz >= self._config.clips.max_seconds:
            rec.full = True
            self._gate.set_freedrive(False)

    def take(self) -> Recording:
        """End recording and hand over the samples. Freedrive ends first."""
        rec = self.current
        if rec is None:
            raise ClipError("Nothing is being recorded")
        self._gate.set_freedrive(False)
        self.current = None
        return rec

    def discard(self) -> None:
        if self.current is not None and self.current.freedrive:
            self._gate.set_freedrive(False)
        self.current = None

    def status(self) -> dict | None:
        rec = self.current
        if rec is None:
            return None
        return {
            "name": rec.name,
            "freedrive": rec.freedrive,
            "seconds": round(max(0, len(rec.q) - 1) / rec.rate_hz, 2),
            "max_seconds": self._config.clips.max_seconds,
            "full": rec.full,
            "left_box_at": rec.left_box_at,
        }


def clip_from_recording(rec: Recording, config: Config) -> Clip:
    """Trim the still time off both ends and check the result. Slow, so run it outside the bridge lock."""
    start, end = trim_still(rec.q, rec.rate_hz)
    if end - start < 2:
        raise ClipError("The arm did not move, so there is nothing to save. To keep a position, use Save pose.")
    clip = Clip(
        name=rec.name,
        kind="clip",
        rate_hz=rec.rate_hz,
        q=tuple(rec.q[start:end]),
        pose=tuple(rec.pose[start:end]),
        tcp_offset=config.tool.tcp_offset,
        arm=config.robot.name,
        recorded=now_text(),
    )
    check_clip(clip, config)
    return clip


def pose_clip(name: str, q: Joints6, pose: Pose6, config: Config) -> Clip:
    clip = Clip(check_name(name), "pose", 1.0, (tuple(q),), (tuple(pose),), config.tool.tcp_offset, config.robot.name, now_text())  # type: ignore[arg-type]
    check_clip(clip, config)
    return clip


# Playback


class PlayState(Enum):
    IDLE = "idle"
    PREPARING = "preparing"
    APPROACH = "approach"
    PLAYING = "playing"


class ClipPlayer:
    def __init__(self, gate: MotionGate, config: Config, store: ClipStore, lock: threading.RLock, report: Callable[[str], None]) -> None:
        self._gate = gate
        self._config = config
        self._store = store
        self._lock = lock
        self._report = report
        self.state = PlayState.IDLE
        self.name = ""
        self.kind = ""
        self.requested_speed = 1.0
        self.speed = 0.0
        self._approach_speed: float | None = None
        self.slowed_by = ""
        self._generation = 0
        self._approach: list[Joints6] = []
        self._play: list[Joints6] = []
        self._index = 0
        self._settle_ticks = 0
        self.path: list[tuple[float, float, float]] = []

    @property
    def active(self) -> bool:
        return self.state is not PlayState.IDLE

    def play(self, name: str, speed: float, *, pose_only: bool = False, approach_speed: float | None = None) -> str:
        """Start getting ready to play. Call with the bridge lock held.

        approach_speed is the tool speed cap, in m/s, for the move to the
        start. None means the configured approach speed.
        """
        name = check_name(name)
        if not self._store.exists(name):
            self._store.load(name)  # raises with the list of saved names
        if self._gate.latched:
            raise ClipError(f"Stopped: {self._gate.latch_reason} Resume first.")
        self._generation += 1
        self.state = PlayState.PREPARING
        self.name = name
        self.kind = ""
        self.requested_speed = speed
        self.speed = 0.0
        self.slowed_by = ""
        self._approach_speed = approach_speed
        self._approach, self._play, self._index = [], [], 0
        gen = self._generation
        threading.Thread(target=self._prepare, args=(gen, name, speed, pose_only), name="clip-prepare", daemon=True).start()
        return f'Getting ready to play "{name}"'

    def cancel(self) -> None:
        """Forget the current clip. Call with the lock held, after stopping the gate if it moved."""
        self._generation += 1
        self.state = PlayState.IDLE
        self._approach, self._play, self._index = [], [], 0
        self.path = []

    def stop(self, reason: str) -> bool:
        """Stop and hold, without latching. Returns False if nothing was playing."""
        if not self.active:
            return False
        moving = self.state in (PlayState.APPROACH, PlayState.PLAYING)
        self.cancel()
        if moving:
            self._gate.stop(reason, latch=False)
        return True

    def tick(self) -> None:
        if self.state not in (PlayState.APPROACH, PlayState.PLAYING):
            return
        if not self._gate.active:
            self.cancel()  # a stop ended the run
            return
        queue = self._approach if self.state is PlayState.APPROACH else self._play
        if self._index >= len(queue):
            if self.state is PlayState.APPROACH and self._play:
                self.state = PlayState.PLAYING
                self._index = 0
                self._report(self._playing_text())
                queue = self._play
            else:
                # Hold the last setpoint until the robot, which trails
                # them, is there too.
                self._settle_ticks += 1
                if not self._gate.settled() and self._settle_ticks * self._gate.dt < SETTLE_S:
                    try:
                        self._gate.servo_joints(queue[-1])
                    except MotionRefused as e:
                        self._report(f'Error: "{self.name}" stopped: {e}')
                        self.cancel()
                    return
                self._gate.finish()
                done = "At pose" if self.kind == "pose" else "Finished"
                self._report(f'{done}: "{self.name}"')
                self.cancel()
                return
        try:
            self._gate.servo_joints(queue[self._index])
        except MotionRefused as e:
            self._report(f'Error: "{self.name}" stopped: {e}')
            self.cancel()
            return
        self._index += 1

    def status(self) -> dict | None:
        if not self.active:
            return None
        queue = self._approach if self.state is PlayState.APPROACH else self._play
        dt = self._gate.dt
        return {
            "name": self.name,
            "kind": self.kind,
            "state": self.state.value,
            "requested_speed": self.requested_speed,
            "speed": round(self.speed, 3),
            "slowed_by": self.slowed_by,
            "elapsed": round(self._index * dt, 2),
            "seconds": round(len(queue) * dt, 2),
            "path": self.path,
        }

    def text(self) -> str:
        if self.state is PlayState.PREPARING:
            return f'Getting ready to play "{self.name}"'
        if self.state is PlayState.APPROACH:
            how = "slowly " if self._approach_speed is None else ""
            return f'Moving {how}to the start of "{self.name}"'
        return self._playing_text()

    def _playing_text(self) -> str:
        text = f'Playing "{self.name}" at {self.speed:.2f} of recorded speed'
        if self.slowed_by:
            text += f", slowed by {self.slowed_by}"
        return text

    # Worker thread

    def _prepare(self, gen: int, name: str, speed: float, pose_only: bool) -> None:
        def cancelled() -> bool:
            return gen != self._generation

        try:
            clip = self._store.load(name)
            if pose_only and clip.kind != "pose":
                raise ClipError(f'"{name}" is a clip, not a pose. Play it with /clip/play')
            check_clip(clip, self._config, self._gate.workspace)
            play = plan_play(clip, speed, self._gate.new_joint_path(), cancelled)
            for _attempt in range(3):
                here = self._wait_still(cancelled)
                approach = plan_approach(
                    here, play.start, self._gate.new_joint_path(),
                    self._approach_speed or self._config.limits.approach_speed, self._config.limits.max_speed, cancelled,
                )
                path = self._tool_path([here, *approach, *play.setpoints])
                with self._lock:
                    if cancelled():
                        return
                    q = self._gate.begin_joints()
                    if max(abs(a - b) for a, b in zip(q, here)) > START_DRIFT_RAD:
                        self._gate.finish()
                        continue  # the arm moved while planning; plan again from here
                    self.kind = clip.kind
                    self.speed = play.speed
                    self.slowed_by = play.slowed_by
                    self._approach, self._play, self._index = approach, play.setpoints, 0
                    self._settle_ticks = 0
                    self.path = path
                    self.state = PlayState.APPROACH
                    if approach:
                        self._report(self.text())
                    return
            raise ClipError("The arm kept moving while the clip was being prepared")
        except (ClipError, MotionRefused) as e:
            with self._lock:
                if cancelled():
                    return
                self.cancel()
            self._report(f"Error: {e}")
        except Exception as e:  # never leave the player stuck preparing
            log.exception("Preparing a clip failed")
            with self._lock:
                if not cancelled():
                    self.cancel()
            self._report(f"Error: could not prepare \"{name}\": {e}")

    def _tool_path(self, setpoints: list[Joints6]) -> list[tuple[float, float, float]]:
        """Where the tool will go, thinned to at most PATH_POINTS, in millimetre-rounded metres."""
        if not setpoints:
            return []
        picked = [setpoints[i] for i in _thin(len(setpoints), -(-len(setpoints) // PATH_POINTS))]
        tcp = self._config.tool.tcp_offset
        return [tuple(round(v, 4) for v in kinematics.position(q, tcp)) for q in picked]  # type: ignore[misc]

    def _wait_still(self, cancelled: Callable[[], bool]) -> Joints6:
        deadline = time.monotonic() + SETTLE_TIMEOUT_S
        last: Joints6 | None = None
        last_t = 0.0
        still_since: float | None = None
        while True:
            if cancelled():
                raise ClipError("Cancelled")
            with self._lock:
                if self._gate.latched:
                    raise ClipError(f"Stopped: {self._gate.latch_reason}")
                q = self._gate.actual_joints()
            now = time.monotonic()
            if last is not None:
                rate = max(abs(a - b) for a, b in zip(q, last)) / max(now - last_t, 1e-3)
                if rate < STILL_RAD_PER_S:
                    still_since = still_since or now
                    if now - still_since >= STILL_FOR_S:
                        return q
                else:
                    still_since = None
            if now > deadline:
                raise ClipError("The arm did not come to rest, so the clip did not start")
            last, last_t = q, now
            time.sleep(0.02)


def _thin(n: int, stride: int) -> list[int]:
    """Every stride-th index below n, and always the last."""
    picked = list(range(0, n, max(1, stride)))
    if picked and picked[-1] != n - 1:
        picked.append(n - 1)
    return picked


# Preview


def preview_clip(gate: MotionGate, config: Config, clip: Clip, here: Joints6, speed: float) -> dict:
    """What playing the clip from joints `here` would do, without moving the arm.

    Uses the same checks and planning as ClipPlayer, so it shows the motion
    that Play would make and raises ClipError where Play would refuse. Times
    in seconds, lengths in metres.
    """
    check_clip(clip, config, gate.workspace)
    play = plan_play(clip, speed, gate.new_joint_path())
    approach = plan_approach(
        here, play.start, gate.new_joint_path(), config.limits.approach_speed, config.limits.max_speed
    )
    q = [here, *approach, *play.setpoints]
    dt, tcp = gate.dt, config.tool.tcp_offset
    tip = [kinematics.position(v, tcp) for v in q]
    top, top_at = 0.0, 0.0
    for i in range(1, len(tip)):
        v = dist(tip[i], tip[i - 1]) / dt
        if v > top:
            top, top_at = v, i * dt
    nearest = min((gate.table.lowest(v) for v in q), key=lambda low: low.height)
    frames = []
    for i in _thin(len(q), max(round(1.0 / (PREVIEW_FPS * dt)), -(-len(q) // PREVIEW_FRAMES))):
        m = matrix(kinematics.orientation(q[i]))
        frames.append({
            "t": round(i * dt, 3),
            "arm": [[round(c, 4) for c in p] for p in kinematics.chain(q[i], tcp)],
            "axes": {axis: [round(m[r][c], 4) for r in range(3)] for c, axis in enumerate("xyz")},
        })
    return {
        "name": clip.name,
        "kind": clip.kind,
        "speed": round(play.speed, 3),
        "slowed_by": play.slowed_by,
        "approach_seconds": round(len(approach) * dt, 2),
        "seconds": round((len(q) - 1) * dt, 2),
        "top_speed": round(top, 4),
        "top_speed_at": round(top_at, 2),
        "clearance": round(nearest.height, 4),
        "clearance_part": nearest.part,
        "frames": frames,
    }
