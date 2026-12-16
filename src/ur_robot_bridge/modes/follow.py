"""Target following.

Targets arrive at the sender's rate through on_target(). The servo loop calls
tick() once per servo period. Each tick moves a setpoint toward the filtered
target with capped speed and acceleration, and sends it through the motion
gate. Times are seconds from a monotonic clock, passed in by the caller.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from ..config import Config
from ..filters import OneEuro3
from ..limits import Limiter, MotionGate, MotionProfile, MotionRefused, OrientationProfile, TargetCheck, Verdict
from ..rotation import angle_between, quat_from_rotvec, tool_orientation
from ..vec import Vec3, dist
from ..watchdog import Watchdog


class FollowState(Enum):
    IDLE = "idle"
    PAUSED = "paused"  # targets stopped; the next one moves the arm again, like idle
    APPROACH = "approach"
    FOLLOW = "follow"

    @property
    def moving(self) -> bool:
        return self in (FollowState.APPROACH, FollowState.FOLLOW)


# A turn larger than this at the start of a run is announced, since the wrist
# moves visibly for a few seconds before the tool settles.
TURN_NOTICE = math.radians(15)


@dataclass
class FollowStats:
    accepted: int = 0
    rejected: int = 0
    clamped: int = 0
    ignored: int = 0
    last_reject_reason: str = ""


class FollowMode:
    def __init__(self, gate: MotionGate, config: Config) -> None:
        self._gate = gate
        self._limits = config.limits
        self._limiter = Limiter(config.limits)
        self._filter = OneEuro3(config.filter.min_cutoff, config.filter.beta, config.filter.d_cutoff)
        self._profile = MotionProfile(config.limits.max_accel, (config.limits.box_min, config.limits.box_max))
        self._turn = OrientationProfile(config.limits.max_angular_accel)
        self._base_orientation = quat_from_rotvec(config.tool.orientation)
        self._orientation_goal = self._base_orientation
        self._watchdog = Watchdog(config.limits.watchdog_s)
        self.state = FollowState.IDLE
        self.stats = FollowStats()
        self._last_accepted: Vec3 | None = None
        self._goal: Vec3 | None = None
        # The latest target as sent and as accepted, kept after a stop, for the window.
        self.last_target: tuple[Vec3, Vec3 | None, float] | None = None
        # Set when a run starts with a large turn, for the bridge to announce once.
        self.turn_notice: str | None = None
        # The latest tool angles (yaw, tilt_x, tilt_y) as sent and as used, in radians.
        self.last_angles: tuple[Vec3, Vec3] = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))

    @property
    def workspace(self):
        return self._limiter.workspace

    def clamp_angles(self, angles: Vec3 | None) -> tuple[Vec3, bool]:
        """Tool angles held to the configured ranges. None means the config orientation."""
        if angles is None:
            return (0.0, 0.0, 0.0), False
        limits = (self._limits.max_yaw, self._limits.max_tilt, self._limits.max_tilt)
        held = tuple(max(-m, min(m, a)) for a, m in zip(angles, limits))
        return held, held != tuple(angles)  # type: ignore[return-value]

    def on_target(self, point: Vec3, now: float, angles: Vec3 | None = None) -> TargetCheck:
        """Take a target in metres in the base frame, and optional tool angles in radians.

        Angles are (yaw, tilt_x, tilt_y) from the configured tool orientation.
        Without them the tool returns to the configured orientation.
        """
        if self._gate.latched:
            self.stats.ignored += 1
            return TargetCheck(Verdict.IGNORED, reason=f"Stopped: {self._gate.latch_reason}")

        try:
            actual = self._gate.actual_position()
        except Exception as e:
            self.stop(f"Could not read the robot position: {e}")
            self.stats.ignored += 1
            return TargetCheck(Verdict.IGNORED, reason=self._gate.latch_reason)

        check = self._limiter.check_target(point, last_accepted=self._last_accepted, actual=actual)
        accepted = check.point if check.verdict is not Verdict.REJECT else None
        self.last_target = (tuple(point), accepted, now)  # type: ignore[assignment]
        held, angles_clamped = self.clamp_angles(angles)
        self.last_angles = (tuple(angles) if angles is not None else held, held)  # type: ignore[assignment]
        if check.verdict is Verdict.REJECT:
            self.stats.rejected += 1
            self.stats.last_reject_reason = check.reason
            return check

        if not self.state.moving:
            try:
                start = self._gate.begin()
            except MotionRefused as e:
                self._to_idle()
                self.stats.ignored += 1
                return TargetCheck(Verdict.IGNORED, reason=str(e))
            self._profile.reset(start[0])
            self._turn.reset(start[1])
            self._filter.reset()
            self.state = FollowState.FOLLOW if check.verdict is Verdict.FOLLOW else FollowState.APPROACH
            turn = angle_between(start[1], tool_orientation(self._base_orientation, *held))
            if turn > TURN_NOTICE:
                to = "the angle sent" if angles is not None else "its resting angle"
                self.turn_notice = f"The tool turns {math.degrees(turn):.0f}° to {to} first, over a few seconds"

        assert check.point is not None
        self.stats.accepted += 1
        if check.clamped or angles_clamped:
            self.stats.clamped += 1
        self._last_accepted = check.point
        self._orientation_goal = tool_orientation(self._base_orientation, *held)
        self._goal = self._filter(check.point, now)
        self._watchdog.feed(now)
        return check

    def tick(self, now: float) -> None:
        """Advance one servo period."""
        if not self.state.moving or self._goal is None:
            return
        if self._watchdog.expired(now):
            self._gate.stop("No targets for the watchdog timeout", latch=False)
            self._to_idle()
            self.state = FollowState.PAUSED
            return
        speed = self._limits.approach_speed if self.state is FollowState.APPROACH else self._limits.max_speed
        setpoint = self._profile.step(self._goal, speed, self._gate.dt)
        orientation = self._turn.step(self._orientation_goal, self._limits.max_angular_speed, self._gate.dt)
        try:
            self._gate.servo_to(setpoint, orientation)
        except MotionRefused:
            self._to_idle()
            return
        if self.state is FollowState.APPROACH and dist(setpoint, self._goal) <= self._limits.max_step:
            self.state = FollowState.FOLLOW

    def turn_left(self) -> float:
        """How far the tool still has to turn to its goal orientation, in radians."""
        if not self.state.moving:
            return 0.0
        return angle_between(self._turn.orientation, self._orientation_goal)

    @property
    def goal(self) -> Vec3 | None:
        """The filtered target the arm is heading for, while following."""
        return self._goal

    @property
    def filter(self) -> OneEuro3:
        return self._filter

    def stop(self, reason: str = "Stop requested", *, by_sender: bool = False) -> None:
        """Stop and latch. Targets are ignored until resume()."""
        self._gate.stop(reason, latch=True, by_sender=by_sender)
        self._to_idle()

    def release(self) -> None:
        """Hand the arm to another mode. Ends a run without latching or counting a stop."""
        if self.state.moving:
            self._gate.finish()
        self._to_idle()

    def resume(self, *, by_sender: bool = False) -> None:
        self._gate.resume(by_sender=by_sender)

    def _to_idle(self) -> None:
        self.state = FollowState.IDLE
        self._orientation_goal = self._base_orientation
        self._last_accepted = None
        self._goal = None
        self._watchdog.disarm()
        self._filter.reset()
