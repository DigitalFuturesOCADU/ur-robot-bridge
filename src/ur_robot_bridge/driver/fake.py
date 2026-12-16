"""In-memory robot for tests and offline UI work.

It tracks commanded setpoints perfectly and records every call, so tests can
check what reached the driver and in what order.
"""

from __future__ import annotations

import math

from .. import kinematics
from ..rotation import conj, mul, quat_from_rotvec, rotvec_from_quat
from .base import DriverError, Joints6, Pose6, RobotState

DEFAULT_POSE: Pose6 = (0.0, -0.65, 0.4, 3.1416, 0.0, 0.0)
DEFAULT_TCP: Pose6 = (0.0, 0.0, 0.194, 0.0, 0.0, 0.0)
# Joint positions near DEFAULT_POSE with the tool pointing down, elbow up.
SEED_Q: Joints6 = (-1.5708, -1.9, -1.4, -1.4, 1.5708, -1.5708)


class FakeDriver:
    def __init__(self, pose: Pose6 = DEFAULT_POSE, tcp_offset: Pose6 = DEFAULT_TCP) -> None:
        self._pose = tuple(pose)
        self._tcp_offset = tuple(tcp_offset)
        self._q: Joints6 = SEED_Q
        self._q_stale = True  # joint positions follow the pose lazily, by inverse kinematics
        self.freedrive_on = False
        self._connected = False
        self._protective_stop = False
        self._has_control = True
        self.speed_fraction = 1.0
        self.calls: list[str] = []
        self.keepalives = 0
        self.setpoints: list[Pose6] = []
        self.joint_setpoints: list[Joints6] = []

    # Driver interface

    def connect(self) -> None:
        self.calls.append("connect")
        self._connected = True

    def disconnect(self) -> None:
        self.calls.append("disconnect")
        self._connected = False

    def state(self) -> RobotState:
        return RobotState(
            connected=self._connected,
            protective_stop=self._protective_stop,
            robot_mode="running" if self._connected else "disconnected",
            safety_status="protective_stop" if self._protective_stop else "normal",
            has_control=self._has_control,
            speed_fraction=self.speed_fraction,
        )

    def tcp_pose(self) -> Pose6:
        self._require_connected()
        return self._pose  # type: ignore[return-value]

    def joint_positions(self) -> Joints6:
        self._require_connected()
        if self._q_stale:
            try:
                self._q = self._walk_joints_to(self._pose)
            except ValueError as e:
                raise DriverError(f"Fake arm cannot reach {self._pose}: {e}") from e
            self._q_stale = False
        return self._q

    def _walk_joints_to(self, pose: Pose6) -> Joints6:
        """Joints for pose, found by walking from the last known joints in short
        steps, as the arm itself got there. Joints are worked out only when
        read, so the last ones can be far behind."""
        start_p, start_o = kinematics.frame(self._q, self._tcp_offset)
        goal_o = quat_from_rotvec(tuple(pose[3:]))  # type: ignore[arg-type]
        turn = rotvec_from_quat(mul(goal_o, conj(start_o)))
        span = max(math.dist(start_p, pose[:3]) / 0.02, math.sqrt(sum(v * v for v in turn)) / math.radians(5))
        n = max(1, math.ceil(span))
        q = self._q
        for k in range(1, n + 1):
            t = k / n
            p = tuple(a + (b - a) * t for a, b in zip(start_p, pose[:3]))
            o = mul(quat_from_rotvec(tuple(v * t for v in turn)), start_o)  # type: ignore[arg-type]
            q = kinematics.inverse_step((*p, *rotvec_from_quat(o)), q, self._tcp_offset)  # type: ignore[arg-type]
        return q

    def tcp_offset(self) -> Pose6:
        self._require_connected()
        return self._tcp_offset  # type: ignore[return-value]

    def servo_l(self, pose: Pose6, dt: float, lookahead: float, gain: float) -> None:
        self._require_connected()
        if self._protective_stop:
            raise DriverError("Robot is in a protective stop")
        if not self._has_control:
            raise DriverError("servoL was refused by the robot")
        self.calls.append("servo_l")
        self.setpoints.append(tuple(pose))  # type: ignore[arg-type]
        self._pose = tuple(pose)
        self._q_stale = True

    def servo_j(self, q: Joints6, dt: float, lookahead: float, gain: float) -> None:
        self._require_connected()
        if self._protective_stop:
            raise DriverError("Robot is in a protective stop")
        if not self._has_control:
            raise DriverError("servoJ was refused by the robot")
        self.calls.append("servo_j")
        self.joint_setpoints.append(tuple(q))  # type: ignore[arg-type]
        self.set_joints(q)

    def freedrive(self, on: bool) -> None:
        if on:
            self._require_connected()
        self.calls.append("freedrive_on" if on else "freedrive_off")
        self.freedrive_on = on

    def servo_stop(self, decel: float) -> None:
        self.calls.append("servo_stop")

    def stop_script(self) -> None:
        self.calls.append("stop_script")

    def take_control(self) -> None:
        self._require_connected()
        self.calls.append("take_control")
        self._has_control = True

    def keepalive(self) -> None:
        self.keepalives += 1

    # Test controls

    def trigger_protective_stop(self) -> None:
        self._protective_stop = True

    def clear_protective_stop(self) -> None:
        self._protective_stop = False

    def pendant_takes_control(self, pose: Pose6 | None = None) -> None:
        """Simulate jogging on the pendant, which ends the bridge's control script."""
        self._has_control = False
        if pose is not None:
            self.move_by_hand(pose)

    def drop_connection(self) -> None:
        self._connected = False

    def move_by_hand(self, pose: Pose6) -> None:
        """Simulate the arm being moved in freedrive or from the pendant."""
        self._pose = tuple(pose)
        self._q_stale = True

    def set_joints(self, q: Joints6) -> None:
        """Put the arm at joint positions q, as if guided there."""
        self._q = tuple(q)  # type: ignore[assignment]
        self._q_stale = False
        self._pose = kinematics.forward(self._q, self._tcp_offset)

    def _require_connected(self) -> None:
        if not self._connected:
            raise DriverError("Not connected")
