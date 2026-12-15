"""Target following.

Targets arrive at the sender's rate through on_target(). The servo loop calls
tick() once per servo period. Each tick moves a setpoint toward the filtered
target with capped speed and acceleration, and sends it through the motion
gate. Times are seconds from a monotonic clock, passed in by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from ..config import Config
from ..filters import OneEuro3
from ..limits import Limiter, MotionGate, MotionProfile, MotionRefused, OrientationProfile, TargetCheck, Verdict
from ..rotation import quat_from_rotvec
from ..vec import Vec3, dist
from ..watchdog import Watchdog


class FollowState(Enum):
    IDLE = "idle"
    APPROACH = "approach"
    FOLLOW = "follow"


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
        self._profile = MotionProfile(config.limits.max_accel)
        self._turn = OrientationProfile(config.limits.max_angular_accel)
        self._orientation_goal = quat_from_rotvec(config.tool.orientation)
        self._watchdog = Watchdog(config.limits.watchdog_s)
        self.state = FollowState.IDLE
        self.stats = FollowStats()
        self._last_accepted: Vec3 | None = None
        self._goal: Vec3 | None = None

    @property
    def workspace(self):
        return self._limiter.workspace

    def on_target(self, point: Vec3, now: float) -> TargetCheck:
        """Take a target in metres in the base frame."""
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
        if check.verdict is Verdict.REJECT:
            self.stats.rejected += 1
            self.stats.last_reject_reason = check.reason
            return check

        if self.state is FollowState.IDLE:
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

        assert check.point is not None
        self.stats.accepted += 1
        if check.clamped:
            self.stats.clamped += 1
        self._last_accepted = check.point
        self._goal = self._filter(check.point, now)
        self._watchdog.feed(now)
        return check

    def tick(self, now: float) -> None:
        """Advance one servo period."""
        if self.state is FollowState.IDLE or self._goal is None:
            return
        if self._watchdog.expired(now):
            self._gate.stop("No targets for the watchdog timeout", latch=False)
            self._to_idle()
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

    @property
    def filter(self) -> OneEuro3:
        return self._filter

    def stop(self, reason: str = "Stop requested") -> None:
        """Stop and latch. Targets are ignored until resume()."""
        self._gate.stop(reason, latch=True)
        self._to_idle()

    def release(self) -> None:
        """Hand the arm to another mode. Ends a run without latching or counting a stop."""
        if self.state is not FollowState.IDLE:
            self._gate.finish()
        self._to_idle()

    def resume(self) -> None:
        self._gate.resume()

    def _to_idle(self) -> None:
        self.state = FollowState.IDLE
        self._last_accepted = None
        self._goal = None
        self._watchdog.disarm()
        self._filter.reset()
