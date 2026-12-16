"""What the bridge needs from a robot driver.

`driver/ur.py` implements this with ur_rtde and `driver/fake.py` in memory. This
is not a layer for other robot brands. Motion methods here are called only by
the motion gate in `limits.py`.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

Pose6 = tuple[float, float, float, float, float, float]
Joints6 = tuple[float, float, float, float, float, float]


class DriverError(RuntimeError):
    """The driver could not do what was asked, or lost the robot."""


@dataclass(frozen=True)
class RobotState:
    connected: bool
    protective_stop: bool = False
    emergency_stop: bool = False
    robot_mode: str = "unknown"
    safety_status: str = "unknown"
    # False once something else ran on the robot, such as jogging or a program
    # on the pendant. That ends the bridge's control script until take_control().
    has_control: bool = True
    # The pendant's speed slider, 0 to 1.
    speed_fraction: float = 1.0

    @property
    def can_move(self) -> bool:
        return self.connected and not self.protective_stop and not self.emergency_stop


class RobotDriver(Protocol):
    def connect(self) -> None: ...

    def disconnect(self) -> None: ...

    def state(self) -> RobotState: ...

    def tcp_pose(self) -> Pose6:
        """Actual TCP pose in the base frame, using the robot's active TCP."""
        ...

    def joint_positions(self) -> Joints6: ...

    def tcp_offset(self) -> Pose6:
        """The robot's active TCP offset from the flange."""
        ...

    def servo_l(self, pose: Pose6, dt: float, lookahead: float, gain: float) -> None: ...

    def servo_j(self, q: Joints6, dt: float, lookahead: float, gain: float) -> None: ...

    def freedrive(self, on: bool) -> None:
        """Let the arm be guided by hand (teach mode), or end that. Ending must be safe at any time."""
        ...

    def servo_stop(self, decel: float) -> None:
        """Decelerate to a stop. Must be safe to call at any time."""
        ...

    def stop_script(self) -> None: ...

    def take_control(self) -> None:
        """Start the bridge's control script again after the pendant took over.

        Must not move the robot. Raises DriverError if the robot refuses.
        """
        ...

    def keepalive(self) -> None:
        """Called once per servo period, so the robot can tell the bridge is alive.

        Must not move the robot and must be safe to call at any time.
        """
        ...
