"""The joint-space check on /target and /move setpoints.

The robot solves its own inverse kinematics for servoL. The gate solves them
too, with the bridge's UR10e model, so it can stop before the arm reaches a
pose it cannot get to, passes a joint's range, or needs a joint to spin fast
near a straight arm.
"""

import math

import pytest

from ur_robot_bridge import kinematics
from ur_robot_bridge.driver.fake import SEED_Q, FakeDriver
from ur_robot_bridge.limits import MotionGate, MotionProfile, MotionRefused, OrientationProfile
from ur_robot_bridge.messages import Message
from ur_robot_bridge.rotation import mul, quat_from_rotvec, rotvec_from_quat, tool_orientation

from .conftest import make_config
from .test_bridge import make_bridge, run
from .test_move import move, until_idle

TILT_30 = (0.0, math.radians(30), 0.0)


def tilted(config, angles):
    return tool_orientation(quat_from_rotvec(config.tool.orientation), *angles)


def gate_at(pose, q=None):
    """A gate on a fake arm at this pose, or at these joints."""
    config = make_config()
    driver = FakeDriver(pose=pose)
    if q is not None:
        driver.set_joints(q)
    gate = MotionGate(driver, config)
    gate.connect()
    return gate, driver, config


# Reach


def test_a_target_out_of_reach_is_refused_without_stopping():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.3, target=(0, -65, 40))
    # The far top corner with the tool tilted 30° is beyond the arm.
    for _ in range(3):
        run(bridge, clock, 1.0, target=(-40, -90, 65, 0, 30, 0))
    snap = bridge.snapshot()
    assert snap["targets"]["last_reject_reason"].startswith("Out of reach")
    assert not bridge.gate.latched
    assert snap["recent"][0]["result"].startswith("Refused: Out of reach")


def test_a_move_out_of_reach_is_refused_before_it_starts():
    bridge, driver, clock = make_bridge()
    reply = move(bridge, -40, -90, 65, 0, 30, 0)
    assert reply.startswith("Cannot move: Out of reach")
    run(bridge, clock, 0.5)
    assert driver.setpoints == [] and not bridge.gate.latched


def test_the_same_corner_is_reachable_with_the_tool_down():
    bridge, driver, clock = make_bridge()
    assert move(bridge, -40, -90, 65).startswith("Moving to")
    until_idle(bridge, clock, limit_s=60)
    assert not bridge.gate.latched
    assert driver.tcp_pose()[:3] == pytest.approx((-0.4, -0.9, 0.65), abs=1e-4)


# Joint speed near a straight arm


def test_a_fast_step_near_a_straight_arm_stops_the_arm():
    config = make_config()
    o = tilted(config, TILT_30)
    pose = (0.0, -0.83, 0.64, *rotvec_from_quat(o))
    gate, driver, config = gate_at(pose)
    gate.begin()
    q = driver.joint_positions()
    assert abs(math.degrees(q[2])) < 20  # the elbow is nearly straight here
    # Speed up outward along y, within the tool's speed and acceleration caps.
    profile = MotionProfile(config.limits.max_accel)
    profile.reset(pose[:3])
    with pytest.raises(MotionRefused, match=r"joint would turn at \d+°/s, over the 90°/s cap|full stretch"):
        for _ in range(400):
            gate.servo_to(profile.step((0.0, -0.95, 0.64), config.limits.max_speed, gate.dt), o)
    assert gate.latched


def test_normal_moves_across_the_box_pass_the_joint_check():
    """Corner to corner at full speed with the tool down: no joint stop."""
    bridge, driver, clock = make_bridge()
    corners = [(-40, -90, 15), (40, -40, 65), (40, -90, 15), (-40, -40, 65), (0, -65, 40)]
    for c in corners:
        assert move(bridge, *c, 0, 1).startswith("Moving to"), c
        until_idle(bridge, clock, limit_s=60)
        assert not bridge.gate.latched, bridge.gate.latch_reason


def test_following_a_circle_with_turns_passes_the_joint_check():
    bridge, driver, clock = make_bridge()
    dt = bridge.config.servo.dt
    run(bridge, clock, 8.0, target=(20, -65, 40, 0, 15, 0))
    for i in range(int(8 / dt)):
        t = i * dt
        if i % 4 == 0:
            a = 2 * math.pi * t / 8
            bridge.handle(Message("/target", (20 * math.cos(a), -65 + 20 * math.sin(a), 40, 45 * math.sin(a), 15, 0)))
        bridge.tick()
        clock.t += dt
    assert not bridge.gate.latched, bridge.gate.latch_reason
    assert bridge.mode == "follow"


# Joint range


def wound_wrist():
    """A gate on a fake arm with wrist 3 at 350°, nearly a full turn."""
    config = make_config()
    pose = (0.0, -0.65, 0.4, *config.tool.orientation)
    q = list(kinematics.inverse_near(pose, SEED_Q, config.tool.tcp_offset))
    q[5] = math.radians(350)
    driver = FakeDriver(pose=pose)
    driver.set_joints(q)
    gate = MotionGate(driver, config)
    gate.connect()
    return gate, driver, config


def turned(o, degrees):
    """o turned about the base z axis, which turns wrist 3 with the tool pointing down."""
    return mul(quat_from_rotvec((0.0, 0.0, math.radians(degrees))), o)


def test_a_turn_past_wrist_3_range_is_stopped():
    gate, driver, config = wound_wrist()
    p, o = gate.begin()
    turns = []
    for sign in (1, -1):
        g, d, c = wound_wrist()
        p, o = g.begin()
        profile = OrientationProfile(c.limits.max_angular_accel)
        profile.reset(o)
        try:
            for _ in range(int(3 / g.dt)):
                g.servo_to(p, profile.step(turned(o, 40 * sign), c.limits.max_angular_speed, g.dt))
            turns.append("ok")
        except MotionRefused as e:
            turns.append(str(e))
    assert "ok" in turns  # one way unwinds
    assert any("wrist 3 joint would pass" in t for t in turns)  # the other way is stopped


def test_reach_check_flags_a_turn_past_the_joint_range():
    gate, driver, config = wound_wrist()
    o = quat_from_rotvec(tuple(driver.tcp_pose()[3:]))
    problems = []
    for a in (-40, 40):
        gate._reach = None
        problems.append(gate.reach_problem((0.0, -0.65, 0.4), turned(o, a)))
    assert any("wrist 3 joint would pass" in p for p in problems)
    assert "" in problems


# The model has to match the robot


def test_follow_refuses_when_the_model_disagrees_with_the_robot():
    config = make_config()
    driver = FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))
    gate = MotionGate(driver, config)
    gate.connect()
    real = driver.tcp_pose
    driver.tcp_pose = lambda: (real()[0] + 0.02, *real()[1:])  # the robot reports the tool 2 cm away
    with pytest.raises(MotionRefused, match="UR10e model puts the tool 2.0 cm"):
        gate.begin()
    assert gate.latched
