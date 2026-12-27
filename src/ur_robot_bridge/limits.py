"""Workspace box, target checks, motion profile, and the motion gate.

The motion gate is the only code that sends motion commands to the driver.
Modes compute setpoints and hand them to the gate, which checks every one
against the box and the speed and acceleration caps before it reaches the
robot. These limits keep motion sensible. They are not a safety system: real
limits come from the robot's safety configuration and from supervision.

All positions are TCP positions in metres in the robot base frame.
"""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from enum import Enum
from typing import NoReturn

from . import kinematics, units
from .clearance import TABLE_CLEARANCE, TableCheck, TableGuard
from .config import Config, GripperConfig, LimitsConfig
from .driver.base import DriverError, Joints6, RobotDriver
from .gripper import GripperDevice, GripperMove
from .rotation import Quat, angle_between, angular_velocity, conj, mul, quat_from_rotvec, rotate, rotvec_from_quat
from .vec import Vec3, add, dist, is_finite, norm, scale, sub

log = logging.getLogger(__name__)

TCP_POSITION_TOLERANCE = 1e-3  # m
TCP_ROTATION_TOLERANCE = 1e-3  # rad


class Workspace:
    """An axis-aligned box in the robot base frame."""

    def __init__(self, box_min: Vec3, box_max: Vec3) -> None:
        self.min = tuple(box_min)
        self.max = tuple(box_max)

    def set(self, box_min: Vec3, box_max: Vec3) -> None:
        """Change the box in place, so everything holding it sees the change."""
        self.min = tuple(box_min)
        self.max = tuple(box_max)

    def holds(self, other: "Workspace", tol: float = 1e-9) -> bool:
        """Whether other lies wholly inside this box."""
        return self.contains(other.min, tol) and self.contains(other.max, tol)

    def clamp(self, p: Vec3) -> tuple[Vec3, bool]:
        out = tuple(min(max(v, lo), hi) for v, lo, hi in zip(p, self.min, self.max))
        return out, out != tuple(p)  # type: ignore[return-value]

    def contains(self, p: Vec3, tol: float = 0.0) -> bool:
        return all(lo - tol <= v <= hi + tol for v, lo, hi in zip(p, self.min, self.max))

    def clamp_with(self, p: Vec3, end_offset: Vec3) -> tuple[Vec3, bool, bool]:
        """Clamp p so that p and p + end_offset are both in the box.

        For a held object reaching end_offset past the tool. The box is convex,
        so both ends inside means the whole object is. The end is kept
        END_MARGIN inside, so a moving arm has room to round off. Returns the
        point, whether it was clamped, and whether the object fits at all this way.
        """
        m = END_MARGIN if any(end_offset) else 0.0
        lows = [max(lo, lo - o + m) for lo, o in zip(self.min, end_offset)]
        highs = [min(hi, hi - o - m) for hi, o in zip(self.max, end_offset)]
        if any(lo > hi for lo, hi in zip(lows, highs)):
            out, clamped = self.clamp(p)
            return out, clamped, False
        out = tuple(min(max(v, lo), hi) for v, lo, hi in zip(p, lows, highs))
        return out, out != tuple(p), True  # type: ignore[return-value]


# How far inside the box a held object's end is kept, at goals.
END_MARGIN = 1e-3  # m


class Verdict(Enum):
    FOLLOW = "follow"
    APPROACH = "approach"
    REJECT = "reject"
    IGNORED = "ignored"


@dataclass(frozen=True)
class TargetCheck:
    verdict: Verdict
    point: Vec3 | None = None
    clamped: bool = False
    reason: str = ""


class Limiter:
    """Decides what to do with each incoming follow target."""

    def __init__(self, limits: LimitsConfig, workspace: Workspace | None = None) -> None:
        self.limits = limits
        self.workspace = workspace or Workspace(limits.box_min, limits.box_max)

    def check_target(
        self, point: Vec3, *, last_accepted: Vec3 | None, actual: Vec3, end_offset: Vec3 = (0.0, 0.0, 0.0)
    ) -> TargetCheck:
        """Clamp a target to the box and check its step.

        With no last accepted target (first target, or the first after a stop),
        the step is measured from the actual TCP position, and a far target
        gets a slow approach instead of a rejection. While following, the step
        is measured from the last accepted target and a far one is rejected.
        """
        if len(point) != 3 or not is_finite(point):
            return TargetCheck(Verdict.REJECT, reason="Target is not three finite numbers")
        # end_offset is a held object, from the gripper tip to its end in the base frame.
        clamped_point, clamped, fits = self.workspace.clamp_with(point, end_offset)
        if not fits:
            return TargetCheck(Verdict.REJECT, clamped_point, clamped, "The held object does not fit in the box pointing this way")
        max_step = self.limits.max_step
        if last_accepted is None:
            near = dist(clamped_point, actual) <= max_step
            return TargetCheck(Verdict.FOLLOW if near else Verdict.APPROACH, clamped_point, clamped)
        step = dist(clamped_point, last_accepted)
        if step > max_step:
            return TargetCheck(
                Verdict.REJECT,
                clamped_point,
                clamped,
                f"Jump of {units.cm_text(step)} is over the {units.cm_text(max_step)} step limit",
            )
        return TargetCheck(Verdict.FOLLOW, clamped_point, clamped)


def braking_speed(d: float, accel: float, dt: float) -> float:
    """The fastest speed from which steps of dt, slowing by accel * dt each, stop within d."""
    if d <= 0.0:
        return 0.0
    delta = accel * dt
    # The closed form below can overrun by up to delta * dt / 8. Take that off first.
    d_safe = max(0.0, d - delta * dt / 8)
    k = (-1.0 + math.sqrt(1.0 + 8.0 * d_safe / (delta * dt))) / 2.0
    return min(k * delta, d / dt)


class MotionProfile:
    """Moves a setpoint toward a goal with capped speed and acceleration.

    Speed is also capped by the stopping distance, so the setpoint slows down
    to arrive at the goal instead of overshooting it.

    With bounds, the setpoint never leaves the box, even when the goal stops
    at a face while the setpoint is still moving toward it. Each axis keeps
    its speed toward a face low enough to stop before reaching it, using an
    equal share of the acceleration cap, so all three axes can brake at once
    in a corner and the total still stays under the cap.
    """

    def __init__(self, max_accel: float, bounds: tuple[Vec3, Vec3] | None = None) -> None:
        self.max_accel = max_accel
        self.bounds = bounds
        self.position: Vec3 = (0.0, 0.0, 0.0)
        self.velocity: Vec3 = (0.0, 0.0, 0.0)

    def reset(self, position: Vec3) -> None:
        self.position = tuple(position)  # type: ignore[assignment]
        self.velocity = (0.0, 0.0, 0.0)

    def step(self, goal: Vec3, max_speed: float, dt: float) -> Vec3:
        if self.bounds is not None:
            # Bounds that change, as a held object turns, can leave the goal or
            # the setpoint outside. Heading for the goal held inside brings it back in.
            goal = tuple(min(max(v, lo), hi) for v, lo, hi in zip(goal, *self.bounds))  # type: ignore[assignment]
        to_goal = sub(goal, self.position)
        d = norm(to_goal)
        if d > 0.0:
            speed = min(max_speed, math.sqrt(2.0 * self.max_accel * d), d / dt)
            desired = scale(to_goal, speed / d)
        else:
            desired = (0.0, 0.0, 0.0)
        dv_max = self.max_accel * dt
        if self.bounds is None:
            dv = sub(desired, self.velocity)
            dv_len = norm(dv)
            if dv_len > dv_max:
                dv = scale(dv, dv_max / dv_len)
            self.velocity = add(self.velocity, dv)
        else:
            self.velocity = self._bounded_velocity(desired, dv_max, dt)
        self.position = add(self.position, scale(self.velocity, dt))
        return self.position

    def _bounded_velocity(self, desired: Vec3, dv_max: float, dt: float) -> Vec3:
        lo, hi = self.bounds  # type: ignore[misc]
        a_axis = self.max_accel / math.sqrt(3.0)
        # Per axis, the allowed velocities: slow enough to stop before either face.
        env = [
            (-braking_speed(p - l, a_axis, dt), braking_speed(h - p, a_axis, dt))
            for p, l, h in zip(self.position, lo, hi)
        ]
        # First the braking that must happen now, which is at most a_axis * dt per
        # axis in a fixed box. A box that shrinks, as a held object turns, can ask
        # for more, so it is held to the cap too.
        base = tuple(min(max(v, e[0]), e[1]) for v, e in zip(self.velocity, env))
        brake = sub(base, self.velocity)
        if norm(brake) > dv_max:
            base = add(self.velocity, scale(brake, dv_max / norm(brake)))
        budget = max(0.0, dv_max - norm(sub(base, self.velocity)))
        # Then move toward the desired velocity with what is left. Both ends lie
        # inside the allowed velocities, and so does every point between them.
        want = tuple(min(max(v, e[0]), e[1]) for v, e in zip(desired, env))
        free = sub(want, base)
        free_len = norm(free)
        if free_len > budget:
            free = scale(free, budget / free_len)
        return add(base, free)


class OrientationProfile:
    """Turns an orientation toward a goal with capped angular speed and acceleration.

    Works like MotionProfile, with an angular velocity vector in the base frame,
    so the caps hold by construction and the tool slows down to arrive.
    """

    def __init__(self, max_accel: float) -> None:
        self.max_accel = max_accel
        self.orientation: Quat = (1.0, 0.0, 0.0, 0.0)
        self.velocity: Vec3 = (0.0, 0.0, 0.0)

    def reset(self, orientation: Quat) -> None:
        self.orientation = orientation
        self.velocity = (0.0, 0.0, 0.0)

    def step(self, goal: Quat, max_speed: float, dt: float) -> Quat:
        to_goal = rotvec_from_quat(mul(goal, conj(self.orientation)))
        remaining = norm(to_goal)
        if remaining > 0.0:
            speed = min(max_speed, math.sqrt(2.0 * self.max_accel * remaining), remaining / dt)
            desired = scale(to_goal, speed / remaining)
        else:
            desired = (0.0, 0.0, 0.0)
        dw = sub(desired, self.velocity)
        dw_len = norm(dw)
        dw_max = self.max_accel * dt
        if dw_len > dw_max:
            dw = scale(dw, dw_max / dw_len)
        self.velocity = add(self.velocity, dw)
        self.orientation = mul(quat_from_rotvec(scale(self.velocity, dt)), self.orientation)
        return self.orientation


# How far a joint may turn from zero. UR e-Series joints allow +-360 degrees.
JOINT_RANGE = 2 * math.pi - 1e-3
JOINT_NAMES = ("base", "shoulder", "elbow", "wrist 1", "wrist 2", "wrist 3")

# Checking that a target can be reached walks the straight line to it in
# steps this long, or this much turn, carrying the joint solution along.
REACH_STEP = 0.04  # m
REACH_TURN = math.radians(8)
# A joint turning more than this over one of those steps means the path
# passes a straight arm, where the joints would have to swing round.
REACH_JUMP = math.radians(30)

# A move or pose has ended when the robot is this close to its last setpoint.
# The robot trails its setpoints, further with the pendant's speed slider
# turned down, so the last setpoint is held until it gets there.
SETTLE_M = 5e-4  # m
SETTLE_RAD = 2e-3  # rad, tool turn
SETTLE_Q = 1e-3  # rad, each joint
SETTLE_S = 4.0  # s, give up waiting after this

PENDANT_TOOK_CONTROL = (
    "The pendant took control, by jogging or running a program. "
    "Press Resume in the window to hand control back to the bridge"
)

# Names for the caps a joint setpoint is measured against, as the window says them.
CAP_NAMES = {
    "joint_speed": "the joint speed cap",
    "joint_accel": "the joint acceleration cap",
    "speed": "the speed cap",
    "accel": "the acceleration cap",
    "turn": "the angular speed cap",
    "turn_accel": "the angular acceleration cap",
}
SPEED_CAPS = ("joint_speed", "speed", "turn")  # the rest are accelerations


@dataclass
class JointStep:
    """One joint setpoint measured against the caps. reason is set if it breaks a hard rule."""

    q: Joints6
    reason: str = ""
    ratios: dict[str, float] | None = None
    qd: tuple[float, ...] = ()
    position: Vec3 = (0.0, 0.0, 0.0)
    velocity: Vec3 = (0.0, 0.0, 0.0)
    orientation: Quat = (1.0, 0.0, 0.0, 0.0)
    w: Vec3 = (0.0, 0.0, 0.0)
    height: float = 0.0  # the lowest part of the arm above the table
    table: str = ""  # set if the arm must stop here to keep off the table

    def over(self, slack: float = 1.0) -> str:
        """The first cap this step goes over, or why it is too near the table, or an empty string."""
        if self.reason:
            return self.reason
        for name, r in (self.ratios or {}).items():
            if r > slack * (1 + 1e-6) + 1e-9:
                return f"Setpoint is at {r:.2f} times {CAP_NAMES[name]}"
        return self.table


class JointPath:
    """Follows a run of joint setpoints, one servo period apart, and measures each.

    The motion gate uses it to check every joint setpoint. Clip planning uses
    the same class to check a whole path before it runs, so a planned clip
    never trips the gate.
    """

    def __init__(self, config: Config, workspace: Workspace) -> None:
        self._limits = config.limits
        self._tcp = config.tool.tcp_offset
        self._workspace = workspace
        self.dt = config.servo.dt
        # A held object, from the gripper tip to its end in the tool frame.
        self.end_offset: Vec3 = (0.0, 0.0, 0.0)
        self._table = TableGuard(TableCheck(config), config.limits.max_accel, self.dt)
        self.q: Joints6 | None = None
        self._qd: tuple[float, ...] = (0.0,) * 6
        self._p: Vec3 = (0.0, 0.0, 0.0)
        self._v: Vec3 = (0.0, 0.0, 0.0)
        self._o: Quat = (1.0, 0.0, 0.0, 0.0)
        self._w: Vec3 = (0.0, 0.0, 0.0)

    def reset(self, q: Joints6) -> None:
        """Start from q, at rest."""
        self.q = tuple(q)  # type: ignore[assignment]
        self._qd = (0.0,) * 6
        self._p, self._o = kinematics.frame(q, self._tcp)
        self._table.reset(self.q)  # type: ignore[arg-type]
        self._v = (0.0, 0.0, 0.0)
        self._w = (0.0, 0.0, 0.0)

    def measure(self, q: Joints6) -> JointStep:
        if self.q is None:
            return JointStep(tuple(q), "Joint setpoint sent before begin_joints()")
        if len(q) != 6 or not is_finite(q):
            return JointStep(tuple(q), "Joint setpoint is not six finite numbers")
        q = tuple(float(v) for v in q)  # type: ignore[assignment]
        for i, v in enumerate(q):
            if abs(v) > JOINT_RANGE:
                return JointStep(q, f"Joint {i + 1} setpoint of {math.degrees(v):.0f} degrees is out of range")
        position, orientation = kinematics.frame(q, self._tcp)
        if not self._workspace.contains(position, tol=1e-6):
            return JointStep(q, f"Setpoint {_fmt(position)} is outside the workspace box")
        problem = object_problem(self._workspace, position, orientation, self.end_offset)
        if problem:
            return JointStep(q, problem)
        height, table = self._table.measure(q)
        lim, dt = self._limits, self.dt
        qd = tuple((a - b) / dt for a, b in zip(q, self.q))
        velocity = scale(sub(position, self._p), 1.0 / dt)
        w = angular_velocity(self._o, orientation, dt)
        ratios = {
            "joint_speed": max(abs(v) for v in qd) / lim.max_joint_speed,
            "joint_accel": max(abs(a - b) for a, b in zip(qd, self._qd)) / dt / lim.max_joint_accel,
            "speed": norm(velocity) / lim.max_speed,
            "accel": norm(sub(velocity, self._v)) / dt / lim.max_accel,
            "turn": angle_between(self._o, orientation) / dt / lim.max_angular_speed,
            "turn_accel": norm(sub(w, self._w)) / dt / lim.max_angular_accel,
        }
        return JointStep(q, "", ratios, qd, position, velocity, orientation, w, height, table)

    def commit(self, step: JointStep) -> None:
        self.q = step.q
        self._qd = step.qd
        self._p = step.position
        self._v = step.velocity
        self._o = step.orientation
        self._w = step.w
        self._table.commit(step.height)


class MotionRefused(RuntimeError):
    """The gate refused to move the robot. Motion has been stopped."""


class TcpMismatch(MotionRefused):
    """The robot's active TCP differs from the config."""


class MotionGate:
    """The only path from the bridge to driver motion commands."""

    def __init__(self, driver: RobotDriver, config: Config) -> None:
        self._driver = driver
        self._cfg = config
        # The box from the config, fixed while the bridge runs.
        self.full_box = Workspace(config.limits.box_min, config.limits.box_max)
        # The working area, which can only be the full box or smaller. Every
        # check reads this one object, so a change reaches them all.
        self.workspace = Workspace(config.limits.box_min, config.limits.box_max)
        self.dt = config.servo.dt
        self.latched = False
        self.latch_reason = ""
        # True only while every latching stop since the last resume came from a
        # sender's /stop. Any other stop must be cleared at the window.
        self.sender_can_resume = False
        self.stop_count = 0
        self.last_stop_reason = ""
        self._tcp_checked = False
        self._prev: Vec3 | None = None
        self._prev_vel: Vec3 = (0.0, 0.0, 0.0)
        self._prev_q: Quat = (1.0, 0.0, 0.0, 0.0)
        self._prev_w: Vec3 = (0.0, 0.0, 0.0)
        self._joints = JointPath(config, self.workspace)
        self._joint_run = False
        # Joint positions for the last servoL setpoint, from the bridge's
        # UR10e model, so joint speed and range are checked for those too.
        self._servo_q: Joints6 | None = None
        # Keeps the arm's wrists, elbow and gripper off the table, for those setpoints.
        self.table = TableCheck(config)
        self._table = TableGuard(self.table, config.limits.max_accel, self.dt)
        # The last goal found reachable, with its joints, to start the next check from.
        self._reach: tuple[Vec3, Quat, Joints6] | None = None
        # A held object, from the gripper tip to its end in the tool frame. Its
        # end is held to the box as well as the tool, in every mode.
        self.object_offset: Vec3 = (0.0, 0.0, 0.0)
        self.freedrive_on = False

    # Lifecycle

    def connect(self) -> None:
        self._driver.connect()
        self.check_tcp()

    def shutdown(self) -> None:
        """Stop motion, then end the robot program, then disconnect."""
        self.stop("Bridge shutting down", latch=True)
        try:
            self._driver.stop_script()
        except Exception:
            pass
        finally:
            self._driver.disconnect()

    def check_tcp(self) -> None:
        actual = self._driver.tcp_offset()
        expected = self._cfg.tool.tcp_offset
        pos_err = dist(actual[:3], expected[:3])
        rot_err = dist(actual[3:], expected[3:])
        if pos_err > TCP_POSITION_TOLERANCE or rot_err > TCP_ROTATION_TOLERANCE:
            self._tcp_checked = False
            reason = (
                f"The robot's active TCP {_fmt(actual)} does not match tool.tcp_offset "
                f"{_fmt(expected)} in the config. Set the TCP on the pendant or fix the config."
            )
            self.stop(reason, latch=True)
            raise TcpMismatch(reason)
        self._tcp_checked = True

    # State

    def actual_position(self) -> Vec3:
        return tuple(self._driver.tcp_pose()[:3])  # type: ignore[return-value]

    def actual_orientation(self) -> Quat:
        return quat_from_rotvec(tuple(self._driver.tcp_pose()[3:]))  # type: ignore[arg-type]

    def actual_pose(self):
        return tuple(self._driver.tcp_pose())

    def actual_joints(self) -> Joints6:
        return tuple(self._driver.joint_positions())  # type: ignore[return-value]

    def settled(self) -> bool:
        """Whether the robot has reached the last setpoint sent, within SETTLE_*."""
        if self._joint_run:
            q = self._joints.q
            return q is not None and max(abs(a - b) for a, b in zip(self.actual_joints(), q)) <= SETTLE_Q
        if self._prev is None:
            return True
        pose = self.actual_pose()
        return (
            dist(pose[:3], self._prev) <= SETTLE_M
            and angle_between(quat_from_rotvec(tuple(pose[3:])), self._prev_q) <= SETTLE_RAD  # type: ignore[arg-type]
        )

    def distance_to_setpoint(self) -> float:
        """How far the tool is from the last servoL setpoint, in metres."""
        if self._prev is None:
            return 0.0
        return dist(self.actual_pose()[:3], self._prev)

    @property
    def active(self) -> bool:
        """True between begin() or begin_joints() and the next stop or finish()."""
        return self._prev is not None or self._joint_run

    def new_joint_path(self) -> JointPath:
        """A JointPath with the gate's rules, for checking a planned path ahead of time."""
        path = JointPath(self._cfg, self.workspace)
        path.end_offset = self.object_offset
        return path

    def servo_joints_now(self) -> Joints6 | None:
        """The joints for the last setpoint, as the joint check worked them out."""
        return self._servo_q

    def set_working_area(self, box_min: Vec3, box_max: Vec3) -> None:
        """Make the working area smaller than the full box, or the full box again.

        Never larger: an area outside the config's box raises ValueError. The
        bridge refuses changes while the arm moves.
        """
        area = Workspace(box_min, box_max)
        if not self.full_box.holds(area) or any(lo >= hi for lo, hi in zip(area.min, area.max)):
            raise ValueError("The working area must lie inside the config's box")
        self.workspace.set(area.min, area.max)

    def set_object(self, offset: Vec3) -> None:
        """Set the held object, from the gripper tip to its end in the tool frame."""
        self.object_offset = tuple(offset)  # type: ignore[assignment]
        self._joints.end_offset = self.object_offset

    def object_end(self, position: Vec3, orientation: Quat) -> Vec3:
        return add(position, rotate(orientation, self.object_offset))

    # Motion

    def begin(self) -> tuple[Vec3, Quat]:
        """Start a run of setpoints from the actual TCP pose, and return it."""
        self._require_can_move()
        self._joint_run = False
        pose = self._driver.tcp_pose()
        position: Vec3 = tuple(pose[:3])  # type: ignore[assignment]
        orientation = quat_from_rotvec(tuple(pose[3:]))  # type: ignore[arg-type]
        if not self.workspace.contains(position, tol=1e-3):
            self._refuse(
                f"The tool is outside the workspace box, at {_fmt(position)}. "
                "Move it inside with the teach pendant, then resume"
            )
        if object_problem(self.workspace, position, orientation, self.object_offset, tol=1e-3):
            self._refuse(
                f"The held object's end is outside the workspace box, at {_fmt(self.object_end(position, orientation))}. "
                "Move the tool with the teach pendant, or set the object length to 0, then resume"
            )
        q = self._check_model(pose)
        try:
            # Joints the model gives for the robot's own TCP pose, near the
            # actual joints, so calibration offsets do not look like a jump.
            self._servo_q = kinematics.inverse_step(tuple(pose), q, self._cfg.tool.tcp_offset)  # type: ignore[arg-type]
        except ValueError:
            self._refuse("The bridge's UR10e model cannot match the robot's pose. Check the TCP and the arm model")
        self._table.reset(self._servo_q)
        self._prev = position
        self._prev_vel = (0.0, 0.0, 0.0)
        self._prev_q = orientation
        self._prev_w = (0.0, 0.0, 0.0)
        return position, orientation

    def _check_model(self, pose) -> Joints6:
        """Read the joints, and refuse if the bridge's UR10e model disagrees with
        the robot's own TCP pose, since the joint checks rely on that model."""
        q = self.actual_joints()
        model = kinematics.forward(q, self._cfg.tool.tcp_offset)
        error = dist(model[:3], pose[:3])
        turn = angle_between(quat_from_rotvec(tuple(model[3:])), quat_from_rotvec(tuple(pose[3:])))  # type: ignore[arg-type]
        if error > kinematics.KINEMATICS_TOLERANCE or turn > 2 * kinematics.KINEMATICS_TOLERANCE:
            self._refuse(
                f"The bridge's UR10e model puts the tool {units.cm_text(error)} from where the robot reports it. "
                "The bridge needs a UR10e with the TCP set as in the config"
            )
        return q

    def begin_joints(self) -> Joints6:
        """Start a run of joint setpoints from the actual joint positions, and return them.

        Refuses if the bridge's model of the arm disagrees with the robot's own
        TCP pose, because the box checks on joint setpoints rely on that model.
        """
        self._require_can_move()
        pose = self._driver.tcp_pose()
        q = self._check_model(pose)
        if not self.workspace.contains(tuple(pose[:3]), tol=1e-3):  # type: ignore[arg-type]
            self._refuse(
                f"The tool is outside the workspace box, at {_fmt(tuple(pose[:3]))}. "
                "Move it inside with the teach pendant, then resume"
            )
        here = quat_from_rotvec(tuple(pose[3:]))  # type: ignore[arg-type]
        if object_problem(self.workspace, tuple(pose[:3]), here, self.object_offset, tol=1e-3):  # type: ignore[arg-type]
            self._refuse(
                f"The held object's end is outside the workspace box, at {_fmt(self.object_end(tuple(pose[:3]), here))}. "  # type: ignore[arg-type]
                "Move the tool with the teach pendant, or set the object length to 0, then resume"
            )
        self._prev = None
        self._joints.reset(q)
        self._joint_run = True
        return q

    def servo_joints(self, q: Joints6) -> None:
        """Send one joint setpoint, one servo period after the previous one."""
        self._require_can_move()
        if not self._joint_run:
            self._refuse("Joint setpoint sent before begin_joints()")
        step = self._joints.measure(q)
        problem = step.over()
        if problem:
            self._refuse(problem)
        try:
            self._driver.servo_j(step.q, self.dt, self._cfg.servo.lookahead, self._cfg.servo.gain)
        except DriverError as e:
            self.stop(f"Driver error: {e}", latch=True)
            raise MotionRefused(str(e)) from e
        self._joints.commit(step)

    def finish(self) -> None:
        """End a run that has come to rest. Not a stop: nothing is latched or counted."""
        try:
            self._driver.servo_stop(self._cfg.limits.max_accel)
        except Exception:
            pass
        self._servo_q = None
        self._prev = None
        self._prev_vel = (0.0, 0.0, 0.0)
        self._joint_run = False

    def set_freedrive(self, on: bool) -> None:
        """Let a person guide the arm by hand, or end that. Ending never raises."""
        if not on:
            if self.freedrive_on:
                self.freedrive_on = False
                try:
                    self._driver.freedrive(False)
                except Exception:
                    pass
            return
        self._require_can_move()
        if self.active:
            raise MotionRefused("The arm is moving. Wait until it stops")
        try:
            self._driver.freedrive(True)
        except DriverError as e:
            raise MotionRefused(f"Could not start freedrive: {e}") from e
        self.freedrive_on = True

    def servo_to(self, position: Vec3, orientation: Quat) -> None:
        """Send one setpoint, one servo period after the previous one."""
        self._require_can_move()
        if self._prev is None or self._joint_run:
            self._refuse("Setpoint sent before begin()")
        if len(position) != 3 or not is_finite(position):
            self._refuse("Setpoint is not three finite numbers")
        if not self.workspace.contains(position, tol=1e-6):
            self._refuse(f"Setpoint {_fmt(position)} is outside the workspace box")
        limits = self._cfg.limits
        step = dist(position, self._prev)
        if step > limits.max_speed * self.dt * (1 + 1e-6) + 1e-9:
            self._refuse(f"Setpoint step of {units.cm_text(step, 3)} is over the speed cap")
        velocity = scale(sub(position, self._prev), 1.0 / self.dt)
        accel = norm(sub(velocity, self._prev_vel)) / self.dt
        if accel > limits.max_accel * (1 + 1e-6) + 1e-6:
            self._refuse(f"Setpoint acceleration of {units.cm(accel):.1f} cm/s^2 is over the cap")
        if len(orientation) != 4 or not is_finite(orientation):
            self._refuse("Setpoint orientation is not a quaternion")
        problem = object_problem(self.workspace, position, orientation, self.object_offset)
        if problem:
            self._refuse(problem)
        turn = angle_between(self._prev_q, orientation)
        if turn > limits.max_angular_speed * self.dt * (1 + 1e-6) + 1e-9:
            self._refuse(f"Setpoint turn of {math.degrees(turn):.2f} degrees is over the angular speed cap")
        w = angular_velocity(self._prev_q, orientation, self.dt)
        ang_accel = norm(sub(w, self._prev_w)) / self.dt
        if ang_accel > limits.max_angular_accel * (1 + 1e-6) + 1e-6:
            self._refuse(f"Setpoint angular acceleration of {units.deg(ang_accel):.0f} degrees/s^2 is over the cap")

        pose = (*position, *rotvec_from_quat(orientation))
        q = self._servo_joints_for(pose)
        height, problem = self._table.measure(q)
        if problem:
            self._refuse(f"{problem}. Press Resume in the window, then send points higher up or with the tool turned less")
        try:
            self._driver.servo_l(pose, self.dt, self._cfg.servo.lookahead, self._cfg.servo.gain)
        except DriverError as e:
            self.stop(f"Driver error: {e}", latch=True)
            raise MotionRefused(str(e)) from e
        self._servo_q = q
        self._table.commit(height)
        self._prev = tuple(position)  # type: ignore[assignment]
        self._prev_vel = velocity
        self._prev_q = orientation
        self._prev_w = w

    def _servo_joints_for(self, pose) -> Joints6:
        """The joints a servoL setpoint needs, checked for reach, range and speed.

        The robot solves its own inverse kinematics for servoL. Near a straight
        arm a small tool step needs a large joint turn, which the robot would
        meet with a protective stop or a fast, surprising move. The bridge
        stops first, with a reason.
        """
        assert self._servo_q is not None
        try:
            q = kinematics.inverse_step(pose, self._servo_q, self._cfg.tool.tcp_offset, iterations=20)
        except ValueError:
            self._refuse(f"The arm cannot reach {_fmt(pose)}: it is at full stretch there")
        problem = _joint_range_problem(q)
        if problem:
            self._refuse(problem)
        cap = self._cfg.limits.max_follow_joint_speed
        speeds = [abs(a - b) / self.dt for a, b in zip(q, self._servo_q)]
        i = max(range(6), key=lambda k: speeds[k])
        if speeds[i] > cap * (1 + 1e-6):
            self._refuse(
                f"The {JOINT_NAMES[i]} joint would turn at {math.degrees(speeds[i]):.0f}°/s, over the "
                f"{math.degrees(cap):.0f}°/s cap. The arm is nearly straight here. "
                "Send points closer to the base or lower, then press Resume in the window"
            )
        return q

    def reach_problem(self, goal: Vec3, orientation: Quat) -> str:
        """Why the tool cannot get to goal with this orientation, or "" if it can.

        Walks the straight line from where the arm is, or from the last goal
        checked when that is close, carrying the joint solution along. For
        rejecting a target or move before it starts, rather than stopping the
        arm partway. It also says when a part of the arm would be at the table.
        The gate still checks every setpoint.
        """
        tcp = self._cfg.tool.tcp_offset
        start = None
        if self._reach is not None and dist(self._reach[0], goal) <= 4 * self._cfg.limits.max_step:
            start = self._reach
        elif self._prev is not None and self._servo_q is not None:
            start = (self._prev, self._prev_q, self._servo_q)
        else:
            try:
                pose = self._driver.tcp_pose()
                q0 = kinematics.inverse_step(tuple(pose), self.actual_joints(), tcp)  # type: ignore[arg-type]
            except Exception:
                return ""  # cannot tell from here; begin() and the gate decide
            start = (tuple(pose[:3]), quat_from_rotvec(tuple(pose[3:])), q0)  # type: ignore[arg-type]
        p0, o0, q = start
        turn = rotvec_from_quat(mul(orientation, conj(o0)))
        n = max(1, math.ceil(max(dist(p0, goal) / REACH_STEP, norm(turn) / REACH_TURN)))
        height = self.table.lowest(q).height
        for k in range(1, n + 1):
            t = k / n
            p = add(p0, scale(sub(goal, p0), t))
            o = mul(quat_from_rotvec(scale(turn, t)), o0)
            try:
                q_next = kinematics.inverse_step((*p, *rotvec_from_quat(o)), q, tcp)
            except ValueError:
                self._reach = None
                return f"Out of reach: the arm cannot get the tool to {_fmt(goal)} at this angle. Try lower, closer to the base, or with less tilt"
            if max(abs(a - b) for a, b in zip(q_next, q)) > REACH_JUMP:
                self._reach = None
                return (
                    f"The way to {_fmt(goal)} passes a straight arm, where the joints would swing round. "
                    "Try lower, closer to the base, or with less tilt"
                )
            # Close to the table is refused, except on the way up from there.
            low = self.table.lowest(q_next).height
            if low < TABLE_CLEARANCE and (low < height - 1e-6 or k == n):
                self._reach = None
                return f"{self.table.problem(q_next)}. Try higher, or with the tool turned less"
            q, height = q_next, low
        problem = _joint_range_problem(q)
        if problem:
            self._reach = None
            return problem
        self._reach = (tuple(goal), orientation, q)  # type: ignore[assignment]
        return ""

    def keepalive(self) -> None:
        """Tell the robot the bridge is alive. Never raises, never moves."""
        try:
            self._driver.keepalive()
        except Exception:
            pass

    def stop(self, reason: str, *, latch: bool, by_sender: bool = False) -> None:
        """Stop motion. Never raises. A latched stop needs resume().

        by_sender marks a stop a sender asked for with /stop, which a sender's
        /resume may clear. Every other latching stop is cleared at the window.
        """
        self.set_freedrive(False)
        try:
            self._driver.servo_stop(self._cfg.limits.max_accel)
        except Exception:
            pass
        self._prev = None
        self._prev_vel = (0.0, 0.0, 0.0)
        self._servo_q = None
        self._reach = None
        self._joint_run = False
        self.stop_count += 1
        self.last_stop_reason = reason
        if latch:
            self.sender_can_resume = by_sender and (self.sender_can_resume or not self.latched)
            self.latched = True
            self.latch_reason = reason

    def resume(self, *, by_sender: bool = False) -> None:
        """Clear a latched stop. Refuses while the robot cannot move, and refuses
        a sender unless the stop came only from senders."""
        if by_sender and self.latched and not self.sender_can_resume:
            raise MotionRefused(f"Stopped at the window or by the robot ({self.latch_reason}). Resume there")
        state = self._driver.state()
        if not state.connected:
            raise MotionRefused("Not connected to the robot")
        if state.protective_stop or state.emergency_stop:
            raise MotionRefused("Clear the stop on the pendant first")
        if not state.has_control:
            if by_sender:
                raise MotionRefused("The pendant has control. Resume at the window")
            try:
                self._driver.take_control()
            except DriverError as e:
                raise MotionRefused(str(e)) from e
        if not self._tcp_checked:
            self.check_tcp()
        self.latched = False
        self.latch_reason = ""
        self.sender_can_resume = False

    def _require_can_move(self) -> None:
        if self.latched:
            raise MotionRefused(f"Stopped: {self.latch_reason} Resume to continue.")
        if self.freedrive_on:
            raise MotionRefused("Freedrive is on. Save or discard the recording first")
        if not self._tcp_checked:
            raise MotionRefused("The robot's TCP has not been checked against the config")
        state = self._driver.state()
        if not state.connected:
            self._refuse("Lost connection to the robot")
        if state.emergency_stop:
            self._refuse("Emergency stop")
        if state.protective_stop:
            self._refuse("Protective stop")
        if not state.has_control:
            self._refuse(PENDANT_TOOK_CONTROL)

    def _refuse(self, reason: str) -> NoReturn:
        self.stop(reason, latch=True)
        raise MotionRefused(reason)


def object_problem(workspace: Workspace, position: Vec3, orientation: Quat, offset: Vec3, tol: float = 1e-6) -> str:
    """Why a held object's end is outside the box with the tool here, or ""."""
    if offset == (0.0, 0.0, 0.0):
        return ""
    end = add(position, rotate(orientation, offset))
    if workspace.contains(end, tol=tol):
        return ""
    return f"The held object's end at {_fmt(end)} is outside the workspace box"


def _joint_range_problem(q) -> str:
    for i, v in enumerate(q):
        if abs(v) > JOINT_RANGE:
            name = JOINT_NAMES[i]
            return f"The {name} joint would pass {math.degrees(v):.0f}°, beyond its range. Turn it back toward 0° on the pendant"
    return ""


def _fmt(values: tuple[float, ...]) -> str:
    """A point in cm, or a pose in cm and degrees, for messages people read."""
    text = units.cm_text(values[:3], 2)
    if len(values) == 6:
        text += " turned [" + ", ".join(f"{units.deg(v):.1f}" for v in values[3:]) + "] degrees"
    return text


class GripperGate:
    """The only path to gripper moves. Holds them to the configured caps.

    Messages give the opening, speed and force as 0 to 1. The opening is 0 open
    and 1 closed. Speed and force run from the gripper's lowest setting to the
    configured cap, so 1 never means more than the config allows.
    """

    def __init__(self, device: GripperDevice, config: GripperConfig) -> None:
        self.device = device
        self._cfg = config
        self.clamped = 0

    def move(self, closed: float, speed: float = 1.0, force: float = 1.0) -> GripperMove:
        values = (closed, speed, force)
        if not all(math.isfinite(v) for v in values):
            raise MotionRefused("Gripper values must be finite numbers")
        held = tuple(min(1.0, max(0.0, v)) for v in values)
        if held != values:
            self.clamped += 1
        m = self.device.model
        move = GripperMove(
            closed=held[0],
            speed=m.min_speed + held[1] * (self._cfg.max_speed - m.min_speed),
            force=m.min_force + held[2] * (self._cfg.max_force - m.min_force),
        )
        self.device.send_move(move)
        return move

    def hold(self) -> None:
        """Stop the fingers where they are, keeping any grip. Never raises."""
        try:
            self.device.send_hold()
        except Exception:
            log.exception("Could not hold the gripper")

    def activate(self) -> None:
        self.device.send_activate()
