"""The arm's wrists, elbow and gripper kept off the table, on every way to move the arm."""

import itertools
import math

import pytest

from ur_robot_bridge import kinematics
from ur_robot_bridge.clearance import TABLE_CLEARANCE_MOVING, TableCheck
from ur_robot_bridge.clips import ClipError, check_clip, plan_approach, plan_play
from ur_robot_bridge.driver.fake import SEED_Q, FakeDriver
from ur_robot_bridge.limits import MotionGate, MotionRefused
from ur_robot_bridge.messages import Message
from ur_robot_bridge.modes.clips import pose_clip
from ur_robot_bridge.modes.follow import tool_orientation
from ur_robot_bridge.rotation import quat_from_rotvec, rotvec_from_quat

from .conftest import make_config
from .test_bridge import make_bridge
from .test_clips import DOWN, TCP, joint_path, sweep_clip
from .test_look import stream

# A box whose floor lets the tip go low enough for the fingers to reach the table.
LOW_BOX = {"box_min": [-40.0, -90.0, 6.0]}
# On the table past the edge of the box. The tool lies flat there, with a wrist under it.
LOW_LOOK = (110, -60, 6, 20)


def clearance(bridge):
    return bridge.gate.table.lowest(bridge.gate.actual_joints()).height


def stream_and_watch(bridge, clock, seconds, args, every=1 / 30):
    """Stream /look, and return the last result and the least clearance on the way."""
    least, next_send, end, result = 9.0, clock.t, clock.t + seconds, ""
    while clock.t < end:
        if clock.t >= next_send:
            bridge.handle(Message("/look", list(args)))
            result = bridge.snapshot()["recent"][0]["result"]
            next_send += every
        bridge.tick()
        clock.t += bridge.config.servo.dt
        q = bridge.gate.servo_joints_now()
        if q is not None:
            least = min(least, bridge.gate.table.lowest(q).height)
    return result, least


# The measure


def test_heights_agree_with_the_full_model():
    for q in itertools.product((-2.0, 0.4), (-2.2, -0.7), (-1.5, 1.1), (-1.0, 2.0), (-1.6, 0.9), (0.0, 1.3)):
        points = kinematics.chain(q)
        z, up = kinematics.heights(q)
        assert z[1:] == pytest.approx([p[2] for p in points[2:7]], abs=1e-12)
        assert up == pytest.approx(kinematics._flange(q)[2][:3], abs=1e-12)


def test_the_gripper_is_lowest_with_the_tool_down_and_a_wrist_with_it_flat():
    check = TableCheck(make_config())
    down = kinematics.inverse_near((0.0, -0.65, 0.4, *DOWN), SEED_Q, TCP)
    low = check.lowest(down)
    # The closed fingertips reach 25.1 cm from the flange, 5.7 cm past the TCP.
    assert low.part == "gripper" and low.height == pytest.approx(0.4 - 0.057 - 0.052, abs=1e-3)
    flat = (*down[:3], down[3] + math.pi / 2, *down[4:])
    assert check.lowest(flat).part.startswith("wrist")


def test_a_real_arm_with_no_gripper_set_checks_only_the_arm():
    down = kinematics.inverse_near((0.0, -0.65, 0.4, *DOWN), SEED_Q, TCP)
    config = make_config(robot={"target": "robot", "host": "127.0.0.1"}, gripper={"enabled": False})
    assert TableCheck(config).lowest(down).part != "gripper"


def test_every_target_angle_still_works_at_the_floor_of_the_example_box():
    """The check must not take away anything /target could do before."""
    config = make_config()
    check, lim = TableCheck(config), config.limits
    rest = quat_from_rotvec(config.tool.orientation)
    for x, y in ((0.0, -0.65), (0.35, -0.45), (-0.35, -0.8)):
        home = kinematics.inverse_near((x, y, 0.4, *DOWN), SEED_Q, TCP)
        for yaw, a, b in itertools.product((-1, -0.5, 0, 0.5, 1), (-1, 0, 1), (-1, 0, 1)):
            q = home
            for t in (0.25, 0.5, 0.75, 1.0):
                turned = tool_orientation(rest, yaw * lim.max_yaw * t, a * lim.max_tilt * t, b * lim.max_tilt * t)
                q = kinematics.inverse_step((x, y, 0.4 + (lim.box_min[2] - 0.4) * t, *rotvec_from_quat(turned)), q, TCP)
            assert check.problem(q) == ""


# Looking


def test_a_look_that_puts_a_wrist_at_the_table_is_refused_before_the_arm_moves():
    bridge, driver, clock = make_bridge()
    result = stream(bridge, clock, 1.0, "/look", LOW_LOOK)
    assert result.startswith("Refused: The arm's wrist 1 would be") and "table" in result
    assert driver.setpoints == []
    assert not bridge.gate.latched  # the next good point works without Resume
    assert stream(bridge, clock, 1.0, "/look", (5, -70, 6, 30)).startswith(("Looking", "Approaching"))


def test_a_look_that_starts_fine_and_sweeps_low_pauses_clear_of_the_table():
    bridge, driver, clock = make_bridge()
    least = 9.0
    for y in range(0, 60):  # the look point slides out past the box, along the table
        result, low = stream_and_watch(bridge, clock, 0.25, (40 + y * 1.2, -60, 6, 20))
        least = min(least, low)
    assert result.startswith("Refused")
    assert bridge.mode == "paused" and not bridge.gate.latched
    assert least >= TABLE_CLEARANCE_MOVING


def test_a_look_that_ends_right_at_the_clearance_does_not_trip_the_gate():
    bridge, driver, clock = make_bridge()
    result, least = stream_and_watch(bridge, clock, 13.0, (60, -110, 15, 10))
    assert result.startswith("Looking") and not bridge.gate.latched
    assert least >= TABLE_CLEARANCE_MOVING


# Moves


def test_a_move_that_puts_the_fingers_at_the_table_is_refused():
    bridge, driver, clock = make_bridge(limits=LOW_BOX)
    reply = bridge.handle(Message("/move", (0, -65, 10)))
    assert reply.args[0].startswith("Cannot move: The gripper would be 0.9 cm below the table top")
    assert driver.setpoints == []
    assert bridge.handle(Message("/move", (0, -65, 14))).args[0].startswith("Moving")


def test_an_arm_left_near_the_table_can_move_away_but_not_nearer():
    bridge, driver, clock = make_bridge(limits=LOW_BOX)
    driver._pose = (0.0, -0.65, 0.115, 3.1416, 0.0, 0.0)  # as if put there with the pendant
    driver._q_stale = True
    start = clearance(bridge)
    assert start < TABLE_CLEARANCE_MOVING
    assert "table" in bridge.handle(Message("/move", (5, -65, 11.5))).args[0]
    assert bridge.handle(Message("/move", (0, -65, 20))).args[0].startswith("Moving")
    while bridge.mode == "move":
        bridge.tick()
        clock.t += bridge.config.servo.dt
        assert clearance(bridge) >= start - 1e-4
    assert not bridge.gate.latched and driver.tcp_pose()[2] == pytest.approx(0.2, abs=1e-3)


# The gate


def dive(gate, send, speed):
    """Ramp down to a steady speed and keep going. Returns the lowest clearance sent and the speed there."""
    limits, z, v, least = gate._cfg.limits, 0.4, 0.0, 9.0
    with pytest.raises(MotionRefused, match="table top, too close"):
        for _ in range(5000):
            v = min(speed, v + 0.9 * limits.max_accel * gate.dt)
            z -= v * gate.dt
            q = send(z)
            least = min(least, gate.table.lowest(q).height)
    return least, v


@pytest.mark.parametrize("joints", [False, True])
def test_the_gate_stops_a_dive_with_room_to_brake(joints):
    config = make_config(limits=LOW_BOX)
    gate = MotionGate(FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0)), config)
    gate.connect()
    if joints:
        q = gate.begin_joints()
    else:
        rest = gate.begin()[1]

    def send(z):
        nonlocal q
        if joints:
            q = kinematics.inverse_step((0.0, -0.65, z, *DOWN), q, TCP)
            gate.servo_joints(q)
            return q
        gate.servo_to((0.0, -0.65, z), rest)
        return gate.servo_joints_now()

    if not joints:
        q = None
    least, v = dive(gate, send, 0.2)
    assert gate.latched and not gate.sender_can_resume
    assert v == pytest.approx(0.2)
    assert least - v * v / (2 * config.limits.max_accel) >= TABLE_CLEARANCE_MOVING - 1e-4


# Clips and poses


def test_a_clip_or_pose_too_near_the_table_is_not_saved_or_played():
    config = make_config(limits=LOW_BOX)
    with pytest.raises(ClipError, match=r"goes too close to the table at 0.0 s\. The gripper would be"):
        check_clip(sweep_clip(z=0.10), config)
    check_clip(sweep_clip(z=0.14), config)
    pose = (0.0, -0.65, 0.10, *DOWN)
    with pytest.raises(ClipError, match="too close to the table"):
        pose_clip("low", kinematics.inverse_near(pose, SEED_Q, TCP), pose, config)


def tilted(config, x, y, z, tilt_x, tilt_y):
    """Joints for a tilted tool, turned there gradually from fingers down."""
    rest = quat_from_rotvec(config.tool.orientation)
    q = kinematics.inverse_near((0.0, -0.65, 0.3, *DOWN), SEED_Q, TCP)
    for t in (k / 8 for k in range(1, 9)):
        turned = tool_orientation(rest, 0.0, tilt_x * t, tilt_y * t)
        q = kinematics.inverse_step((x * t, -0.65 + (y + 0.65) * t, 0.3 + (z - 0.3) * t, *rotvec_from_quat(turned)), q, TCP)
    return q


def test_the_way_to_a_clip_is_checked_too():
    """Both ends clear the table, but the gripper swings through it on the way between them."""
    config = make_config(limits=LOW_BOX)
    check, path = TableCheck(config), joint_path(config)
    a = tilted(config, 0.213, -0.6, 0.149, -0.496, -0.311)
    b = tilted(config, 0.349, -0.465, 0.157, 0.438, 0.313)
    assert check.problem(a) == "" and check.problem(b) == ""
    with pytest.raises(ClipError, match="The way to the start comes too near the table"):
        plan_approach(a, b, path, 0.05, 0.25)


def test_a_fast_clip_is_slowed_before_it_is_judged():
    """Setpoints too fast for the caps are slowed first, and only then need room to brake."""
    config = make_config(limits=LOW_BOX)
    clip = sweep_clip(seconds=0.5, dx=0.15, z=0.135)
    plan = plan_play(clip, 1.0, joint_path(config))
    assert plan.slowed_by and plan.setpoints
