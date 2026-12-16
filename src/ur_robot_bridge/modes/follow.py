"""Target following, and one-shot moves.

Targets arrive at the sender's rate through on_target(). The servo loop calls
tick() once per servo period. Each tick moves a setpoint toward the filtered
target with capped speed and acceleration, and sends it through the motion
gate. Times are seconds from a monotonic clock, passed in by the caller.

A move (on_move) is the step before streaming: one point, reached in a
straight line and then held, like a MoveL on the pendant. It uses the same
profile and gate as following, and does not need the sender to keep sending.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum

from ..config import Config
from ..filters import OneEuro3
from ..limits import (
    END_MARGIN,
    SETTLE_S,
    Limiter,
    MotionGate,
    MotionProfile,
    MotionRefused,
    OrientationProfile,
    TargetCheck,
    Verdict,
)
from ..rotation import Quat, angle_between, quat_from_rotvec, rotate, tool_angles, tool_orientation
from ..vec import Vec3, dist, norm
from ..watchdog import Watchdog


class FollowState(Enum):
    IDLE = "idle"
    PAUSED = "paused"  # targets stopped; the next one moves the arm again, like idle
    APPROACH = "approach"
    FOLLOW = "follow"
    MOVE = "move"  # a one-shot /move, which ends by itself on arrival

    @property
    def moving(self) -> bool:
        return self in (FollowState.APPROACH, FollowState.FOLLOW, FollowState.MOVE)


# A move has arrived when the setpoint is this close to the goal and this slow,
# and the tool has finished turning.
ARRIVED_M = 1e-5
ARRIVED_M_S = 1e-4
ARRIVED_RAD = 1e-3


# A turn larger than this at the start of a run is announced, since the wrist
# moves visibly for a few seconds before the tool settles.
TURN_NOTICE = math.radians(15)
# How far inside the box a held object's end is kept while braking. Less
# than the END_MARGIN goals keep, so the goals are inside what braking allows.
OBJECT_MARGIN = END_MARGIN / 2


@dataclass
class FollowStats:
    accepted: int = 0
    rejected: int = 0
    clamped: int = 0
    ignored: int = 0
    moves: int = 0
    last_reject_reason: str = ""


class FollowMode:
    def __init__(self, gate: MotionGate, config: Config) -> None:
        self._gate = gate
        self._limits = config.limits
        self._limiter = Limiter(config.limits, gate.workspace)
        self._filter = OneEuro3(config.filter.min_cutoff, config.filter.beta, config.filter.d_cutoff)
        self._profile = MotionProfile(config.limits.max_accel, (gate.workspace.min, gate.workspace.max))
        self._turn = OrientationProfile(config.limits.max_angular_accel)
        self._base_orientation = quat_from_rotvec(config.tool.orientation)
        self._orientation_goal = self._base_orientation
        self._aim = None
        self._watchdog = Watchdog(config.limits.watchdog_s)
        self.state = FollowState.IDLE
        self.stats = FollowStats()
        self._last_accepted: Vec3 | None = None
        self._goal: Vec3 | None = None
        self._settle_ticks = 0
        # The latest target as sent and as accepted, kept after a stop, for the window.
        self.last_target: tuple[Vec3, Vec3 | None, float] | None = None
        # Set when a run starts with a large turn, for the bridge to announce once.
        self.turn_notice: str | None = None
        # The latest tool angles (yaw, tilt_x, tilt_y) as sent and as used, in radians.
        self.last_angles: tuple[Vec3, Vec3] = ((0.0, 0.0, 0.0), (0.0, 0.0, 0.0))
        # A move in progress: where it started, and its speed in m/s.
        self.move_from: Vec3 | None = None
        self.move_speed = 0.0
        # Set for the bridge to report once: a move arrived, or targets took it over.
        self.move_event: str | None = None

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

    @property
    def looking(self) -> bool:
        """Whether the latest goal came from /look."""
        return self._aim is not None

    @property
    def orientation_goal(self) -> Quat | None:
        return self._orientation_goal

    def _set_goal_orientation(self, goal: Quat, aim=None) -> None:
        """Turn toward goal. With an aim, from looking, re-aim from the setpoint each tick instead."""
        self._orientation_goal = goal
        self._aim = aim

    def _step_turn(self) -> Quat:
        if self._aim is not None:
            q = self._gate.servo_joints_now()
            self._orientation_goal = self._aim.goal_from(self._turn.orientation, self._profile.position, q[0] if q else None)
        return self._turn.step(self._orientation_goal, self._limits.max_angular_speed, self._gate.dt)

    def _brake_box(self) -> None:
        """With a held object, brake against the box its end allows through the rest of the turn.

        The end swings on an arc from where the turn is to where it is going.
        Every point of that arc is within the sagitta of the straight line
        between them, so the box is shrunk by both ends, plus the sagitta, plus
        room for the tool to catch up with the end while it swings.
        """
        offset = self._gate.object_offset
        box = (self.workspace.min, self.workspace.max)
        if offset == (0.0, 0.0, 0.0) or self._orientation_goal is None:
            self._profile.bounds = box
            return
        now = rotate(self._turn.orientation, offset)
        then = rotate(self._orientation_goal, offset)
        left = min(math.pi, angle_between(self._turn.orientation, self._orientation_goal))
        sag = norm(offset) * (1.0 - math.cos(left / 2.0)) + OBJECT_MARGIN
        # While turning, the end moves at up to length * turn speed, and the tool
        # needs room to speed up to follow it: v^2 / 2a, with each axis's share of a.
        swing = norm(offset) * norm(self._turn.velocity)
        sag += swing * swing / (2.0 * self._limits.max_accel / math.sqrt(3.0))
        lo, hi = [], []
        for l, h, a, b in zip(*box, now, then):
            low, high = max(l, l - min(a, b) + sag), min(h, h - max(a, b) - sag)
            if low > high:
                low = high = (low + high) / 2.0
            lo.append(low)
            hi.append(high)
        self._profile.bounds = (tuple(lo), tuple(hi))  # type: ignore[assignment]

    def on_target(
        self,
        point: Vec3,
        now: float,
        angles: Vec3 | None = None,
        *,
        orientation: Quat | None = None,
        orientation_held: bool = False,
        aim=None,
    ) -> TargetCheck:
        """Take a target in metres in the base frame, and optional tool angles in radians.

        Angles are (yaw, tilt_x, tilt_y) from the configured tool orientation.
        Without them the tool returns to the configured orientation. Looking
        gives a finished orientation instead, already held to its own limits.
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

        if orientation is None:
            held, angles_clamped = self.clamp_angles(angles)
            self.last_angles = (tuple(angles) if angles is not None else held, held)  # type: ignore[assignment]
            goal_q = tool_orientation(self._base_orientation, *held)
        else:
            goal_q, angles_clamped = orientation, orientation_held
            held = tool_angles(self._base_orientation, goal_q)
            self.last_angles = (held, held)
        end_offset = rotate(goal_q, self._gate.object_offset)
        check = self._limiter.check_target(point, last_accepted=self._last_accepted, actual=actual, end_offset=end_offset)
        accepted = check.point if check.verdict is not Verdict.REJECT else None
        self.last_target = (tuple(point), accepted, now)  # type: ignore[assignment]
        if check.verdict is not Verdict.REJECT:
            assert check.point is not None
            problem = self._gate.reach_problem(check.point, goal_q)
            if problem:
                check = TargetCheck(Verdict.REJECT, check.point, check.clamped, problem)
                self.last_target = (tuple(point), None, now)  # type: ignore[assignment]
        if check.verdict is Verdict.REJECT:
            self.stats.rejected += 1
            self.stats.last_reject_reason = check.reason
            return check

        if not self.state.moving:
            try:
                self._start_run(goal_q, "the angle sent" if angles is not None or orientation is not None else "its resting angle")
            except MotionRefused as e:
                self._to_idle()
                self.stats.ignored += 1
                return TargetCheck(Verdict.IGNORED, reason=str(e))
            self.state = FollowState.FOLLOW if check.verdict is Verdict.FOLLOW else FollowState.APPROACH
        elif self.state is FollowState.MOVE:
            # Targets take over from a move, carrying on from where the arm is.
            self._filter.reset()
            self.move_from = None
            self.move_event = "The move gave way to /target messages"
            self.state = FollowState.FOLLOW if check.verdict is Verdict.FOLLOW else FollowState.APPROACH

        assert check.point is not None
        self.stats.accepted += 1
        if check.clamped or angles_clamped:
            self.stats.clamped += 1
        self._last_accepted = check.point
        self._set_goal_orientation(goal_q, aim)
        self._goal = self._filter(check.point, now)
        self._watchdog.feed(now)
        return check

    def _start_run(self, goal: Quat, to: str) -> None:
        """Begin a run of setpoints from where the tool is. Raises MotionRefused."""
        start = self._gate.begin()
        self._profile.reset(start[0])
        self._turn.reset(start[1])
        self._filter.reset()
        turn = angle_between(start[1], goal)
        if turn > TURN_NOTICE:
            self.turn_notice = f"The tool turns {math.degrees(turn):.0f}° to {to} first, over a few seconds"

    def on_move(self, point: Vec3, now: float, angles: Vec3 | None = None, speed: float | None = None) -> tuple[bool, str]:
        """Go to one point in metres and stop there. Returns (accepted, text).

        Angles work as for on_target. Speed is a fraction of max_speed, above 0
        and at most 1; without it the move runs at the approach speed. A move
        has no step limit and no sender watchdog: it is one deliberate point,
        and it ends by itself when the tool arrives.
        """
        if self._gate.latched:
            self.stats.ignored += 1
            return False, f"Stopped: {self._gate.latch_reason}"
        held, angles_clamped = self.clamp_angles(angles)
        self.last_angles = (tuple(angles) if angles is not None else held, held)  # type: ignore[assignment]
        goal_q = tool_orientation(self._base_orientation, *held)
        goal, clamped, fits = self.workspace.clamp_with(point, rotate(goal_q, self._gate.object_offset))
        problem = "" if fits else "The held object does not fit in the box pointing this way"
        problem = problem or self._gate.reach_problem(goal, goal_q)
        if problem:
            self.last_target = (tuple(point), None, now)  # type: ignore[assignment]
            self.stats.rejected += 1
            self.stats.last_reject_reason = problem
            return False, problem
        self.last_target = (tuple(point), goal, now)  # type: ignore[assignment]
        if not self.state.moving:
            try:
                self._start_run(goal_q, "the angle sent" if angles is not None else "its resting angle")
            except MotionRefused as e:
                self._to_idle()
                self.stats.ignored += 1
                return False, str(e)
        else:
            self._watchdog.disarm()  # a move ends following; it does not need targets
        self.state = FollowState.MOVE
        self._settle_ticks = 0
        self.move_from = self._profile.position
        self.move_speed = self._limits.approach_speed if speed is None else speed * self._limits.max_speed
        self._last_accepted = None
        self._goal = goal
        self._set_goal_orientation(goal_q)
        self.stats.moves += 1
        if clamped or angles_clamped:
            self.stats.clamped += 1
        text = f"Moving to {_cm(goal)} cm at {self.move_speed * 100:.0f} cm/s"
        if clamped:
            text += f", held to the box from {_cm(point)} cm"
            if self.workspace.contains(tuple(v / 10 for v in point), tol=0.02):
                # Divided by 10 it would be inside: likely copied from the pendant, which shows mm.
                text += ". Was this in millimetres? The bridge uses centimetres"
        if angles_clamped:
            text += f", tool angles held to {', '.join(f'{math.degrees(a):.0f}°' for a in held)}"
        return True, text

    def tick(self, now: float) -> None:
        """Advance one servo period."""
        if not self.state.moving or self._goal is None:
            return
        if self.state is FollowState.MOVE:
            self._tick_move()
            return
        if self._watchdog.expired(now):
            self.pause("No targets for the watchdog timeout")
            return
        speed = self._limits.approach_speed if self.state is FollowState.APPROACH else self._limits.max_speed
        orientation = self._step_turn()
        self._brake_box()
        setpoint = self._profile.step(self._goal, speed, self._gate.dt)
        try:
            self._gate.servo_to(setpoint, orientation)
        except MotionRefused:
            self._to_idle()
            return
        if self.state is FollowState.APPROACH and dist(setpoint, self._goal) <= self._limits.max_step:
            self.state = FollowState.FOLLOW

    def _tick_move(self) -> None:
        assert self._goal is not None
        orientation = self._step_turn()
        self._brake_box()
        setpoint = self._profile.step(self._goal, self.move_speed, self._gate.dt)
        try:
            self._gate.servo_to(setpoint, orientation)
        except MotionRefused:
            self._to_idle()
            return
        if (
            dist(setpoint, self._goal) <= ARRIVED_M
            and max(abs(v) for v in self._profile.velocity) <= ARRIVED_M_S
            and angle_between(orientation, self._orientation_goal) <= ARRIVED_RAD
        ):
            # The setpoints are there. Hold the last one until the robot,
            # which trails them, is there too.
            self._settle_ticks += 1
            settled = self._gate.settled()
            if not settled and self._settle_ticks * self._gate.dt < SETTLE_S:
                return
            short = self._gate.distance_to_setpoint()
            self.move_event = f"Arrived at {_cm(self._goal)} cm"
            if not settled:
                self.move_event += (
                    f", but the arm stopped {short * 100:.1f} cm short. "
                    "Check that the pendant's speed slider is at 100%"
                )
            self._gate.finish()
            self._to_idle()

    def move_text(self) -> str:
        if self.state is not FollowState.MOVE or self._goal is None:
            return ""
        left = dist(self._profile.position, self._goal)
        return f"Moving to {_cm(self._goal)} cm at {self.move_speed * 100:.0f} cm/s, {left * 100:.1f} cm to go"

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

    def pause(self, reason: str) -> None:
        """Stop without latching. The next target starts a new run from where the tool is."""
        self._gate.stop(reason, latch=False)
        self._to_idle()
        self.state = FollowState.PAUSED

    def release(self) -> None:
        """Hand the arm to another mode. Ends a run without latching or counting a stop."""
        if self.state.moving:
            self._gate.finish()
        self._to_idle()

    def resume(self, *, by_sender: bool = False) -> None:
        self._gate.resume(by_sender=by_sender)

    def _to_idle(self) -> None:
        self.state = FollowState.IDLE
        self.move_from = None
        self._orientation_goal = self._base_orientation
        self._aim = None
        self._last_accepted = None
        self._goal = None
        self._watchdog.disarm()
        self._filter.reset()


def _cm(p: Vec3) -> str:
    return "[" + ", ".join(f"{v * 100:.1f}" for v in p) + "]"
