"""Where the tool goes, and how it turns, to look at a point. Like a desk lamp.

A sender gives a look point and a distance. The tool goes on the line from a
pivot point above the base (look.pivot_height) to the look point, that far
short of it, so the arm reaches toward what it looks at and, from above, looks
down at things on the table. The tool's resting orientation turns with the base,
by how far the look point is around the base from the box centre. From there
the tool takes the smallest turn that points the chosen look axis at the look
point, up to max_look_turn, then rolls about the look axis if asked.

Pointing the flange sideways along the shoulder's axis lines up wrist 1 and
wrist 3, where small turns of the tool need fast turns of both. Given the
base joint, the aim keeps WRIST_MARGIN away from that, and each servo tick a
turn that would cut across it goes round instead (Aim.goal_from).

Metres and radians, in the robot base frame. See SPEC section 4b.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from .config import LimitsConfig
from .kinematics import Pose6
from .limits import Workspace
from .rotation import Quat, conj, mul, quat_from_axis_angle, quat_from_rotvec, rotate
from .vec import Vec3, add, cross, dot, norm, scale, sub, unit

AXES: dict[str, Vec3] = {
    "+x": (1.0, 0.0, 0.0),
    "-x": (-1.0, 0.0, 0.0),
    "+y": (0.0, 1.0, 0.0),
    "-y": (0.0, -1.0, 0.0),
    "+z": (0.0, 0.0, 1.0),
    "-z": (0.0, 0.0, -1.0),
}

# Below this horizontal distance from the base axis, the look point has no
# clear direction around the base, so the tool's rest does not turn.
NEAR_AXIS = 0.02  # m

# How close the flange's axis may come to the shoulder's axis, where wrist 2 is at 0.
WRIST_MARGIN = math.radians(25.0)
# A turn that would cut across that goes round it instead, this far round at a
# time and this much clear of it.
AROUND_STEP = math.radians(20.0)
AROUND_CLEAR = math.radians(8.0)


@dataclass(frozen=True)
class LookSetting:
    """The tool axis that points at the look point, and how far the held object reaches along it."""

    axis: str = "+z"
    length: float = 0.0  # m

    @property
    def vector(self) -> Vec3:
        return AXES[self.axis]

    def end_offset(self, orientation: Quat) -> Vec3:
        """From the gripper tip to the object's end, in the base frame."""
        return rotate(orientation, scale(self.vector, self.length))


@dataclass(frozen=True)
class LookPose:
    position: Vec3
    orientation: Quat
    clamped: bool  # held to the box, or the turn, roll or swing held to a limit
    notes: tuple[str, ...]  # what was held, for people
    problem: str = ""  # why it cannot be done at all
    aim: "Aim | None" = None  # for re-aiming from where the tool is, on the way


def look_pose(
    look_point: Vec3,
    distance: float,
    roll: float,
    *,
    rest: Quat,
    pivot: Vec3,
    setting: LookSetting,
    limits: LimitsConfig,
    workspace: Workspace,
    base_joint: float | None = None,
    tcp: Pose6 = (0.0,) * 6,
    full_box: Workspace | None = None,
) -> LookPose:
    """The tool pose that looks at look_point from distance, from the gripper tip.

    base_joint is the arm's base joint now, in radians. Without it the aim is
    not kept off the wrist's dead spot. The base turns on the way, so each tick
    re-aims with the base joint of that moment. The swing is measured from the
    centre of full_box, the config's box, when given, so a smaller working area
    does not change which way the tool rests.
    """
    reach = sub(look_point, pivot)
    if norm(reach) < 1e-6:
        return LookPose(look_point, rest, False, (), "The look point is at the pivot above the base. Look somewhere else")
    toward = unit(reach)
    notes: list[str] = []

    swing = _swing(look_point, full_box or workspace)
    if abs(swing) > limits.max_yaw:
        swing = math.copysign(limits.max_yaw, swing)
        notes.append(f"swing held to {math.degrees(swing):.0f}°")
    turned_rest = mul(quat_from_axis_angle((0.0, 0.0, 1.0), swing), rest)
    if abs(roll) > limits.max_yaw:
        roll = math.copysign(limits.max_yaw, roll)
        notes.append(f"roll held to {math.degrees(roll):.0f}°")

    wrist_held = False
    tcp_turn = quat_from_rotvec(tuple(tcp[3:]))  # type: ignore[arg-type]
    aim = Aim(look_point, turned_rest, setting.vector, roll, limits.max_look_turn, tcp_turn)

    def orient(direction: Vec3) -> tuple[Quat, bool]:
        nonlocal wrist_held
        q, held = _aim(turned_rest, setting.vector, direction, roll, limits.max_look_turn)
        if base_joint is not None:
            q, kept_off = _keep_off(q, base_joint, tcp_turn)
            wrist_held = wrist_held or kept_off
        return q, held

    position = sub(look_point, scale(toward, distance))
    orientation, turn_held = orient(toward)
    box_held = False
    for _ in range(3):
        # Holding the tool to the box changes where it looks from, which turns
        # it, which moves the object's end. A few rounds settle it.
        held, clamped, fits = workspace.clamp_with(position, setting.end_offset(orientation))
        if not fits:
            return LookPose(
                held, orientation, True, tuple(notes),
                f"The held object, {setting.length * 100:.0f} cm along {setting.axis}, does not fit in the box pointing this way",
            )
        if not clamped:
            break
        box_held = True
        position = held
        to = sub(look_point, position)
        direction = unit(to) if norm(to) > 1e-6 else toward
        orientation, turn_held = orient(direction)
    else:
        # Still moving after the last round. Hold to the box with the turn as
        # it is, which leaves the aim off by a hair at most.
        position = workspace.clamp_with(position, setting.end_offset(orientation))[0]
    if box_held:
        notes.append("held to the box")
    if turn_held:
        notes.append(f"turn held to {math.degrees(limits.max_look_turn):.0f}°")
    if wrist_held:
        notes.append("aim held off the wrist's dead spot")
    return LookPose(position, orientation, bool(notes), tuple(notes), aim=aim)


@dataclass(frozen=True)
class Aim:
    """How to point at the look point from wherever the tool is, for each servo tick on the way."""

    look_point: Vec3
    rest: Quat  # the resting orientation, turned with the base
    axis: Vec3
    roll: float
    max_turn: float
    tcp_turn: Quat

    def at(self, position: Vec3, base_joint: float | None) -> Quat:
        """The orientation that looks at the look point from position, kept off the wrist's dead spot."""
        to = sub(self.look_point, position)
        if norm(to) < 1e-6:
            to = rotate(self.rest, self.axis)
        q, _ = _aim(self.rest, self.axis, unit(to), self.roll, self.max_turn)
        if base_joint is not None:
            q, _ = _keep_off(q, base_joint, self.tcp_turn)
        return q

    def goal_from(self, current: Quat, position: Vec3, base_joint: float | None) -> Quat:
        """Where to turn next, from current: the aim, or a step round the wrist's dead spot."""
        goal = self.at(position, base_joint)
        if base_joint is None:
            return goal
        shoulder = (math.sin(base_joint), -math.cos(base_joint), 0.0)
        c = rotate(mul(current, conj(self.tcp_turn)), (0.0, 0.0, 1.0))
        g = rotate(mul(goal, conj(self.tcp_turn)), (0.0, 0.0, 1.0))
        w = _around(c, g, shoulder)
        if w is None:
            return goal
        k = cross(c, w)
        if norm(k) < 1e-9:
            return goal
        angle = math.acos(max(-1.0, min(1.0, dot(c, w))))
        return mul(quat_from_axis_angle(unit(k), angle), current)


def _swing(look_point: Vec3, workspace: Workspace) -> float:
    """How far round the base the look point is from the box centre, in radians."""
    if math.hypot(look_point[0], look_point[1]) < NEAR_AXIS:
        return 0.0
    cx = (workspace.min[0] + workspace.max[0]) / 2
    cy = (workspace.min[1] + workspace.max[1]) / 2
    return math.remainder(math.atan2(look_point[1], look_point[0]) - math.atan2(cy, cx), 2 * math.pi)


def _aim(rest: Quat, axis: Vec3, direction: Vec3, roll: float, max_turn: float) -> tuple[Quat, bool]:
    """rest turned the least that points axis along direction, at most max_turn, then rolled."""
    pointing = rotate(rest, axis)
    angle = math.acos(max(-1.0, min(1.0, dot(pointing, direction))))
    k = cross(pointing, direction)
    if norm(k) < 1e-9:
        # Already along it, or straight away from it. Any axis at right angles will do.
        k = cross(pointing, (0.0, 0.0, 1.0))
        if norm(k) < 1e-9:
            k = cross(pointing, (1.0, 0.0, 0.0))
    held = angle > max_turn
    turn = quat_from_axis_angle(unit(k), min(angle, max_turn)) if angle > 1e-9 else (1.0, 0.0, 0.0, 0.0)
    q = mul(turn, rest)
    if roll:
        q = mul(quat_from_axis_angle(rotate(q, axis), roll), q)
    return q, held


def _keep_off(orientation: Quat, base_joint: float, tcp_turn: Quat) -> tuple[Quat, bool]:
    """Turn the least that puts the flange's axis WRIST_MARGIN from the shoulder's axis."""
    shoulder = (math.sin(base_joint), -math.cos(base_joint), 0.0)
    flange = rotate(mul(orientation, conj(tcp_turn)), (0.0, 0.0, 1.0))
    if dot(flange, shoulder) < 0:
        shoulder = scale(shoulder, -1.0)
    angle = math.acos(max(-1.0, min(1.0, dot(flange, shoulder))))
    if angle >= WRIST_MARGIN - 1e-6:
        return orientation, False
    k = cross(shoulder, flange)
    k = unit(k) if norm(k) > 1e-9 else unit(cross(shoulder, (0.0, 0.0, 1.0)))
    return mul(quat_from_axis_angle(k, WRIST_MARGIN - angle), orientation), True


def _around(c: Vec3, g: Vec3, shoulder: Vec3) -> Vec3 | None:
    """A step for the flange's axis from c toward g that goes round the shoulder's axis.

    None when turning straight from c to g stays WRIST_MARGIN clear of it,
    either way along it.
    """
    for s in (shoulder, scale(shoulder, -1.0)):
        if _closest_on_arc(c, g, s) >= WRIST_MARGIN:
            continue
        across = sub(c, scale(s, dot(c, s)))
        e = unit(across) if norm(across) > 1e-9 else unit(cross(s, (0.0, 0.0, 1.0)))
        to_g = sub(g, scale(s, dot(g, s)))
        phi = 0.0
        if norm(to_g) > 1e-9:
            u = unit(to_g)
            phi = math.atan2(dot(cross(e, u), s), dot(e, u))
        step = max(-AROUND_STEP, min(AROUND_STEP, phi))
        theta = max(math.acos(max(-1.0, min(1.0, dot(c, s)))), WRIST_MARGIN + AROUND_CLEAR)
        side = add(scale(e, math.cos(step)), scale(cross(s, e), math.sin(step)))
        return add(scale(s, math.cos(theta)), scale(side, math.sin(theta)))
    return None


def _closest_on_arc(c: Vec3, g: Vec3, s: Vec3) -> float:
    """The smallest angle between s and the shortest arc from c to g, all unit vectors."""
    ends = min(math.acos(max(-1.0, min(1.0, dot(c, s)))), math.acos(max(-1.0, min(1.0, dot(g, s)))))
    n = cross(c, g)
    if norm(n) < 1e-9:
        return ends
    n = unit(n)
    flat = sub(s, scale(n, dot(s, n)))
    if norm(flat) < 1e-9:
        return math.pi / 2
    p = unit(flat)
    if dot(cross(c, p), n) >= 0 and dot(cross(p, g), n) >= 0:
        return math.acos(max(-1.0, min(1.0, dot(p, s))))
    return ends


def looks_at(position: Vec3, orientation: Quat, setting: LookSetting, look_point: Vec3) -> float:
    """How far off the look axis is from the look point, in radians. For tests and the window."""
    pointing = rotate(orientation, setting.vector)
    aim = sub(look_point, position)
    if norm(aim) < 1e-9:
        return 0.0
    return math.acos(max(-1.0, min(1.0, dot(pointing, unit(aim)))))

