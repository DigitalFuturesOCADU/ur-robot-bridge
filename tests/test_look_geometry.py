"""Where the tool goes and how it turns to look at a point. See SPEC 4b."""

import math

import pytest

from ur_robot_bridge.limits import Workspace
from ur_robot_bridge.look import LookSetting, look_pose, looks_at
from ur_robot_bridge.rotation import angle_between, mul, quat_from_axis_angle, quat_from_rotvec, rotate
from ur_robot_bridge.vec import dist, sub, unit

from .conftest import make_config

CONFIG = make_config()
LIMITS = CONFIG.limits
BOX = Workspace(LIMITS.box_min, LIMITS.box_max)
REST = quat_from_rotvec(CONFIG.tool.orientation)
PIVOT = (0.0, 0.0, CONFIG.look.pivot_height)
DOWN = LookSetting()


def look(point, distance, roll=0.0, setting=DOWN):
    return look_pose(point, distance, roll, rest=REST, pivot=PIVOT, setting=setting, limits=LIMITS, workspace=BOX)


def test_the_tool_sits_on_the_line_from_the_shoulder_and_points_at_the_look_point():
    point = (0.0, -0.75, 0.0)  # on the table, in front of the box centre
    pose = look(point, 0.3)
    assert not pose.problem and not pose.clamped
    toward = unit(sub(point, PIVOT))
    assert dist(pose.position, point) == pytest.approx(0.3)
    assert dist(pose.position, tuple(p - 0.3 * t for p, t in zip(point, toward))) < 1e-9
    assert looks_at(pose.position, pose.orientation, DOWN, point) < 1e-9


def test_the_same_message_gives_the_same_pose():
    a = look((0.1, -0.7, 0.05), 0.3)
    b = look((0.1, -0.7, 0.05), 0.3)
    assert a == b


def test_the_rest_turns_with_the_base_like_a_lamp():
    """Look points either side of the box centre turn the tool by mirrored amounts about the vertical."""
    left = look((-0.3, -0.65, 0.05), 0.3)
    right = look((0.3, -0.65, 0.05), 0.3)
    x_left = rotate(left.orientation, (1.0, 0.0, 0.0))
    x_right = rotate(right.orientation, (1.0, 0.0, 0.0))
    assert x_left[0] == pytest.approx(x_right[0], abs=1e-9)
    assert x_left[1] == pytest.approx(-x_right[1], abs=1e-9)
    # The tool's x axis has swung with the base, not stayed fixed.
    centre = look((0.0, -0.65, 0.05), 0.3)
    assert angle_between(left.orientation, centre.orientation) > math.radians(20)


def test_looking_sideways_at_a_person_beside_the_table():
    person = (1.5, -0.65, 0.6)
    pose = look(person, 0.4)
    assert pose.clamped and "held to the box" in pose.notes
    assert BOX.contains(pose.position, tol=1e-9)
    assert looks_at(pose.position, pose.orientation, DOWN, person) < 1e-6


def test_a_turn_past_the_limit_is_held_and_says_so():
    above = (0.0, -0.65, 1.6)
    pose = look(above, 0.5)
    assert any(n.startswith("turn held to 90°") for n in pose.notes)
    assert angle_between(REST, pose.orientation) <= LIMITS.max_look_turn + 1e-6
    assert looks_at(pose.position, pose.orientation, DOWN, above) > math.radians(45)


def test_the_swing_round_the_base_is_held():
    behind = (0.0, 1.0, 0.5)
    pose = look(behind, 0.3)
    assert any(n.startswith("swing held to") for n in pose.notes)


def test_roll_turns_about_the_look_axis_and_keeps_looking():
    point = (0.1, -0.75, 0.0)
    plain = look(point, 0.3)
    rolled = look(point, 0.3, math.radians(40))
    assert looks_at(rolled.position, rolled.orientation, DOWN, point) < 1e-9
    assert angle_between(plain.orientation, rolled.orientation) == pytest.approx(math.radians(40))
    assert look(point, 0.3, math.radians(200)).notes == ("roll held to 90°",)


def test_another_axis_points_instead():
    side = LookSetting("+x")
    point = (0.0, -0.75, 0.0)
    pose = look(point, 0.3, setting=side)
    assert looks_at(pose.position, pose.orientation, side, point) < 1e-6
    assert looks_at(pose.position, pose.orientation, DOWN, point) > math.radians(45)


def test_a_held_object_stays_in_the_box_too():
    stick = LookSetting("+z", 0.2)
    point = (0.0, -0.65, -0.5)  # well below the table, so the tool goes as low as it can
    pose = look(point, 0.1, setting=stick)
    end = tuple(p + o for p, o in zip(pose.position, stick.end_offset(pose.orientation)))
    assert BOX.contains(pose.position, tol=1e-9) and BOX.contains(end, tol=1e-9)
    assert pose.position[2] > LIMITS.box_min[2] + 0.15


def test_an_object_longer_than_the_box_is_refused():
    pose = look((0.0, -0.65, 0.0), 0.3, setting=LookSetting("+z", 1.0))
    assert pose.problem.startswith("The held object, 100 cm along +z, does not fit")


def test_a_look_point_at_the_pivot_is_refused():
    assert look(PIVOT, 0.3).problem


def test_rotations_used_are_unit():
    q = mul(quat_from_axis_angle((0.0, 0.0, 1.0), 0.3), REST)
    assert sum(c * c for c in q) == pytest.approx(1.0)
