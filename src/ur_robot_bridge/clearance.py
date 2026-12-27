"""How far the arm and its gripper are from the table, worked out from the joints.

The workspace box limits the gripper tip. With the tool turned sideways near the
box floor, the tip can be inside the box while a wrist is at the table. The
motion gate uses this to notice that, before the arm starts and at every
setpoint.

Only the table is checked, as a level surface with no edges. Nothing here knows
about the arm meeting itself, its stand, an object on the table, or a person.

Lengths in metres, joints in radians.
"""

from __future__ import annotations

from dataclasses import dataclass

from . import kinematics, units
from .config import Config
from .driver.base import Joints6

# Before the arm starts, every part must keep this far from the table.
TABLE_CLEARANCE = 0.02
# While it moves, the gate stops in time to keep this far. Smaller, so a goal
# that was fine to start toward does not trip the gate on the way in.
TABLE_CLEARANCE_MOVING = 0.01
# Rounding allowed between setpoints when the arm starts closer than that.
SLACK = 1e-5

# A ball around each joint that covers the arm's parts, fitted to Universal
# Robots' UR10e meshes. A straight link between two of them is never lower than
# the lower one. The shoulder is left out, since it never moves up or down.
PARTS = (("elbow", 1, 0.077), ("wrist 1", 3, 0.067), ("wrist 2", 4, 0.071), ("wrist 3", 5, 0.067))

# Corners that hold the whole gripper at every opening: half its width across
# the fingers, half its thickness, and how far from the flange. From the
# outlines the 3D view draws, traced from Robotiq's CAD.
GRIPPERS = {
    "2F-140": (
        (0.038, 0.038, 0.0), (0.038, 0.038, 0.057), (0.071, 0.018, 0.064), (0.104, 0.018, 0.145),
        (0.104, 0.018, 0.151), (0.077, 0.018, 0.227), (0.052, 0.018, 0.244), (0.029, 0.018, 0.251),
    ),
    "2F-85": (
        (0.027, 0.027, 0.0), (0.027, 0.027, 0.040), (0.050, 0.013, 0.053), (0.067, 0.013, 0.112),
        (0.067, 0.013, 0.116), (0.047, 0.013, 0.170), (0.033, 0.013, 0.178), (0.017, 0.013, 0.181),
    ),
}


@dataclass(frozen=True)
class Lowest:
    """The part nearest the table, and its height above the table top."""

    height: float
    part: str

    def text(self) -> str:
        cm = units.cm(self.height)
        where = f"{cm:.1f} cm above" if cm >= 0.05 else f"{-cm:.1f} cm below" if cm <= -0.05 else "at"
        name = "The gripper" if self.part == "gripper" else f"The arm's {self.part}"
        return f"{name} would be {where} the table top"


class TableCheck:
    def __init__(self, config: Config) -> None:
        self._table_z = config.limits.table_z
        # A real arm with no gripper set may hold anything, so only the arm is checked.
        has_gripper = config.gripper.enabled or config.robot.target != "robot"
        self._gripper = GRIPPERS[config.gripper.model] if has_gripper else ()

    def lowest(self, q: Joints6) -> Lowest:
        heights, (rx, ry, rz) = kinematics.heights(q)
        height, part = min((heights[i] - radius, name) for name, i, radius in PARTS)
        if self._gripper:
            rx, ry, flange = abs(rx), abs(ry), heights[5]
            grip = min(flange - rx * x - ry * y + rz * z for x, y, z in self._gripper)
            if grip < height:
                height, part = grip, "gripper"
        return Lowest(height - self._table_z, part)

    def problem(self, q: Joints6) -> str:
        """Why the arm should not be sent to q, or "" if it clears the table."""
        low = self.lowest(q)
        if low.height >= TABLE_CLEARANCE:
            return ""
        return f"{low.text()}. The bridge keeps {units.cm(TABLE_CLEARANCE):.0f} cm clear"


class TableGuard:
    """Follows a run of joint setpoints, and says when to stop to keep off the table.

    An arm that starts closer than the clearance, left there by hand or from the
    pendant, may move away from the table but not nearer to it.
    """

    def __init__(self, check: TableCheck, decel: float, dt: float) -> None:
        self._check = check
        self._decel = decel  # m/s^2, how hard the gate brakes when it stops
        self._dt = dt
        self._height = 0.0
        self._floor = 0.0

    def reset(self, q: Joints6) -> None:
        self.commit(self._check.lowest(q).height, start=True)

    def measure(self, q: Joints6) -> tuple[float, str]:
        """The lowest part's height at q, and why to stop before going there, or ""."""
        low = self._check.lowest(q)
        down = max(0.0, (self._height - low.height) / self._dt)
        ends = low.height - down * down / (2.0 * self._decel)  # after braking from here
        if ends >= self._floor - SLACK:
            return low.height, ""
        return low.height, f"{low.text()}, too close to keep going"

    def commit(self, height: float, *, start: bool = False) -> None:
        self._height = height
        reached = min(TABLE_CLEARANCE_MOVING, height)
        self._floor = reached if start else max(self._floor, reached)
