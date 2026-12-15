"""In-memory robot for tests and offline UI work.

It tracks commanded setpoints perfectly and records every call, so tests can
check what reached the driver and in what order.
"""

from __future__ import annotations

from .. import kinematics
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
        )

    def tcp_pose(self) -> Pose6:
        self._require_connected()
        return self._pose  # type: ignore[return-value]

    def joint_positions(self) -> Joints6:
        self._require_connected()
        if self._q_stale:
            try:
                self._q = kinematics.inverse_near(self._pose, self._q, self._tcp_offset)  # type: ignore[arg-type]
            except ValueError as e:
                raise DriverError(f"Fake arm cannot reach {self._pose}: {e}") from e
            self._q_stale = False
        return self._q

    def tcp_offset(self) -> Pose6:
        self._require_connected()
        return self._tcp_offset  # type: ignore[return-value]

    def servo_l(self, pose: Pose6, dt: float, lookahead: float, gain: float) -> None:
        self._require_connected()
        if self._protective_stop:
            raise DriverError("Robot is in a protective stop")
        self.calls.append("servo_l")
        self.setpoints.append(tuple(pose))  # type: ignore[arg-type]
        self._pose = tuple(pose)
        self._q_stale = True

    def servo_j(self, q: Joints6, dt: float, lookahead: float, gain: float) -> None:
        self._require_connected()
        if self._protective_stop:
            raise DriverError("Robot is in a protective stop")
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

    def keepalive(self) -> None:
        self.keepalives += 1

    # Test controls

    def trigger_protective_stop(self) -> None:
        self._protective_stop = True

    def clear_protective_stop(self) -> None:
        self._protective_stop = False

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
