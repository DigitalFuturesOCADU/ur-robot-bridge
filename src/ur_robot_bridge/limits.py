"""Workspace box, target checks, motion profile, and the motion gate.

The motion gate is the only code that sends motion commands to the driver.
Modes compute setpoints and hand them to the gate, which checks every one
against the box and the speed and acceleration caps before it reaches the
robot. These limits keep motion sensible. They are not a safety system: real
limits come from the robot's safety configuration and from supervision.

All positions are TCP positions in metres in the robot base frame.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from enum import Enum
from typing import NoReturn

from .config import Config, LimitsConfig
from .driver.base import DriverError, RobotDriver
from .rotation import Quat, angle_between, angular_velocity, conj, mul, quat_from_rotvec, rotvec_from_quat
from .vec import Vec3, add, dist, is_finite, norm, scale, sub

TCP_POSITION_TOLERANCE = 1e-3  # m
TCP_ROTATION_TOLERANCE = 1e-3  # rad


class Workspace:
    """An axis-aligned box in the robot base frame."""

    def __init__(self, box_min: Vec3, box_max: Vec3) -> None:
        self.min = tuple(box_min)
        self.max = tuple(box_max)

    def from_normalized(self, n: Vec3) -> Vec3:
        """Convert 0 to 1 values on each axis into metres. Does not clamp.

        This is the one place where normalized message values become metres.
        """
        return tuple(lo + v * (hi - lo) for v, lo, hi in zip(n, self.min, self.max))  # type: ignore[return-value]

    def to_normalized(self, p: Vec3) -> Vec3:
        return tuple((v - lo) / (hi - lo) for v, lo, hi in zip(p, self.min, self.max))  # type: ignore[return-value]

    def clamp(self, p: Vec3) -> tuple[Vec3, bool]:
        out = tuple(min(max(v, lo), hi) for v, lo, hi in zip(p, self.min, self.max))
        return out, out != tuple(p)  # type: ignore[return-value]

    def contains(self, p: Vec3, tol: float = 0.0) -> bool:
        return all(lo - tol <= v <= hi + tol for v, lo, hi in zip(p, self.min, self.max))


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

    def __init__(self, limits: LimitsConfig) -> None:
        self.limits = limits
        self.workspace = Workspace(limits.box_min, limits.box_max)

    def check_target(self, point: Vec3, *, last_accepted: Vec3 | None, actual: Vec3) -> TargetCheck:
        """Clamp a target to the box and check its step.

        With no last accepted target (first target, or the first after a stop),
        the step is measured from the actual TCP position, and a far target
        gets a slow approach instead of a rejection. While following, the step
        is measured from the last accepted target and a far one is rejected.
        """
        if len(point) != 3 or not is_finite(point):
            return TargetCheck(Verdict.REJECT, reason="Target is not three finite numbers")
        clamped_point, clamped = self.workspace.clamp(point)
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
                f"Jump of {step * 1000:.0f} mm is over the {max_step * 1000:.0f} mm step limit",
            )
        return TargetCheck(Verdict.FOLLOW, clamped_point, clamped)


class MotionProfile:
    """Moves a setpoint toward a goal with capped speed and acceleration.

    Speed is also capped by the stopping distance, so the setpoint slows down
    to arrive at the goal instead of overshooting it.
    """

    def __init__(self, max_accel: float) -> None:
        self.max_accel = max_accel
        self.position: Vec3 = (0.0, 0.0, 0.0)
        self.velocity: Vec3 = (0.0, 0.0, 0.0)

    def reset(self, position: Vec3) -> None:
        self.position = tuple(position)  # type: ignore[assignment]
        self.velocity = (0.0, 0.0, 0.0)

    def step(self, goal: Vec3, max_speed: float, dt: float) -> Vec3:
        to_goal = sub(goal, self.position)
        d = norm(to_goal)
        if d > 0.0:
            speed = min(max_speed, math.sqrt(2.0 * self.max_accel * d), d / dt)
            desired = scale(to_goal, speed / d)
        else:
            desired = (0.0, 0.0, 0.0)
        dv = sub(desired, self.velocity)
        dv_len = norm(dv)
        dv_max = self.max_accel * dt
        if dv_len > dv_max:
            dv = scale(dv, dv_max / dv_len)
        self.velocity = add(self.velocity, dv)
        self.position = add(self.position, scale(self.velocity, dt))
        return self.position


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


class MotionRefused(RuntimeError):
    """The gate refused to move the robot. Motion has been stopped."""


class TcpMismatch(MotionRefused):
    """The robot's active TCP differs from the config."""


class MotionGate:
    """The only path from the bridge to driver motion commands."""

    def __init__(self, driver: RobotDriver, config: Config) -> None:
        self._driver = driver
        self._cfg = config
        self.workspace = Workspace(config.limits.box_min, config.limits.box_max)
        self.dt = config.servo.dt
        self.latched = False
        self.latch_reason = ""
        self.stop_count = 0
        self.last_stop_reason = ""
        self._tcp_checked = False
        self._prev: Vec3 | None = None
        self._prev_vel: Vec3 = (0.0, 0.0, 0.0)
        self._prev_q: Quat = (1.0, 0.0, 0.0, 0.0)
        self._prev_w: Vec3 = (0.0, 0.0, 0.0)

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

    @property
    def active(self) -> bool:
        """True between begin() and the next stop."""
        return self._prev is not None

    # Motion

    def begin(self) -> tuple[Vec3, Quat]:
        """Start a run of setpoints from the actual TCP pose, and return it."""
        self._require_can_move()
        pose = self._driver.tcp_pose()
        position: Vec3 = tuple(pose[:3])  # type: ignore[assignment]
        orientation = quat_from_rotvec(tuple(pose[3:]))  # type: ignore[arg-type]
        if not self.workspace.contains(position, tol=1e-3):
            self._refuse(
                f"The tool is outside the workspace box, at {_fmt(position)}. "
                "Move it inside with the teach pendant, then resume"
            )
        self._prev = position
        self._prev_vel = (0.0, 0.0, 0.0)
        self._prev_q = orientation
        self._prev_w = (0.0, 0.0, 0.0)
        return position, orientation

    def servo_to(self, position: Vec3, orientation: Quat) -> None:
        """Send one setpoint, one servo period after the previous one."""
        self._require_can_move()
        if self._prev is None:
            self._refuse("Setpoint sent before begin()")
        if len(position) != 3 or not is_finite(position):
            self._refuse("Setpoint is not three finite numbers")
        if not self.workspace.contains(position, tol=1e-6):
            self._refuse(f"Setpoint {_fmt(position)} is outside the workspace box")
        limits = self._cfg.limits
        step = dist(position, self._prev)
        if step > limits.max_speed * self.dt * (1 + 1e-6) + 1e-9:
            self._refuse(f"Setpoint step of {step * 1000:.2f} mm is over the speed cap")
        velocity = scale(sub(position, self._prev), 1.0 / self.dt)
        accel = norm(sub(velocity, self._prev_vel)) / self.dt
        if accel > limits.max_accel * (1 + 1e-6) + 1e-6:
            self._refuse(f"Setpoint acceleration of {accel:.2f} m/s^2 is over the cap")
        if len(orientation) != 4 or not is_finite(orientation):
            self._refuse("Setpoint orientation is not a quaternion")
        turn = angle_between(self._prev_q, orientation)
        if turn > limits.max_angular_speed * self.dt * (1 + 1e-6) + 1e-9:
            self._refuse(f"Setpoint turn of {math.degrees(turn):.2f} degrees is over the angular speed cap")
        w = angular_velocity(self._prev_q, orientation, self.dt)
        ang_accel = norm(sub(w, self._prev_w)) / self.dt
        if ang_accel > limits.max_angular_accel * (1 + 1e-6) + 1e-6:
            self._refuse(f"Setpoint angular acceleration of {ang_accel:.2f} rad/s^2 is over the cap")

        pose = (*position, *rotvec_from_quat(orientation))
        try:
            self._driver.servo_l(pose, self.dt, self._cfg.servo.lookahead, self._cfg.servo.gain)
        except DriverError as e:
            self.stop(f"Driver error: {e}", latch=True)
            raise MotionRefused(str(e)) from e
        self._prev = tuple(position)  # type: ignore[assignment]
        self._prev_vel = velocity
        self._prev_q = orientation
        self._prev_w = w

    def keepalive(self) -> None:
        """Tell the robot the bridge is alive. Never raises, never moves."""
        try:
            self._driver.keepalive()
        except Exception:
            pass

    def stop(self, reason: str, *, latch: bool) -> None:
        """Stop motion. Never raises. A latched stop needs resume()."""
        try:
            self._driver.servo_stop(self._cfg.limits.max_accel)
        except Exception:
            pass
        self._prev = None
        self._prev_vel = (0.0, 0.0, 0.0)
        self.stop_count += 1
        self.last_stop_reason = reason
        if latch:
            self.latched = True
            self.latch_reason = reason

    def resume(self) -> None:
        """Clear a latched stop. Refuses while the robot cannot move."""
        state = self._driver.state()
        if not state.connected:
            raise MotionRefused("Not connected to the robot")
        if state.protective_stop or state.emergency_stop:
            raise MotionRefused("Clear the stop on the pendant first")
        if not self._tcp_checked:
            self.check_tcp()
        self.latched = False
        self.latch_reason = ""

    def _require_can_move(self) -> None:
        if self.latched:
            raise MotionRefused(f"Stopped: {self.latch_reason} Resume to continue.")
        if not self._tcp_checked:
            raise MotionRefused("The robot's TCP has not been checked against the config")
        state = self._driver.state()
        if not state.connected:
            self._refuse("Lost connection to the robot")
        if state.emergency_stop:
            self._refuse("Emergency stop")
        if state.protective_stop:
            self._refuse("Protective stop")

    def _refuse(self, reason: str) -> NoReturn:
        self.stop(reason, latch=True)
        raise MotionRefused(reason)


def _fmt(values: tuple[float, ...]) -> str:
    return "[" + ", ".join(f"{v:.4f}" for v in values) + "]"
