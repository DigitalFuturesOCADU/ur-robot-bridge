"""/move: one point, reached in a straight line and held, like a MoveL.

/move is a new message that can cause motion (CLAUDE.md rule 3), so these
check that it stays inside the box and the speed caps, that stopping wins,
and how it hands over to and from /target.
"""

import math

import pytest

from ur_robot_bridge.messages import Message, MessageError, Move, Pose, parse_command
from ur_robot_bridge.vec import dist, norm, sub

from .test_bridge import make_bridge, run
from .test_clips import tick_until_idle, wait_ready

START = (0.0, -0.65, 0.4)


def move(bridge, *args):
    return bridge.handle(Message("/move", args)).args[0]


def events(bridge):
    return [m.args[0] for m in bridge.status_updates()]


def speeds(driver, dt):
    pts = [p[:3] for p in driver.setpoints]
    return [dist(a, b) / dt for a, b in zip(pts, pts[1:])]


def until_idle(bridge, clock, limit_s=30.0):
    """Tick until the move ends, with no messages arriving."""
    dt = bridge.config.servo.dt
    t0 = clock.t
    while bridge.mode == "move":
        bridge.tick()
        clock.t += dt
        assert clock.t - t0 < limit_s, "move did not arrive"
    return clock.t - t0


# Parsing


@pytest.mark.parametrize(
    "args, angles, speed",
    [
        ((10, -60, 30), None, None),
        ((10, -60, 30, 45), (45, 0, 0), None),
        ((10, -60, 30, 45, 0.5), (45, 0, 0), 0.5),
        ((10, -60, 30, 45, 10, -5), (45, 10, -5), None),
        ((10, -60, 30, 45, 10, -5, 1), (45, 10, -5), 1.0),
    ],
)
def test_move_arguments_are_read_by_count(args, angles, speed):
    cmd = parse_command(Message("/move", args))
    assert isinstance(cmd, Move)
    assert cmd.point == pytest.approx((0.1, -0.6, 0.3))
    if angles is None:
        assert cmd.angles is None
    else:
        assert cmd.angles == pytest.approx(tuple(math.radians(a) for a in angles))
    assert cmd.speed == speed


@pytest.mark.parametrize("args", [(), (1, 2), (1, 2, 3, 4, 5, 6, 7, 8), (1, 2, 3, 0, 0), (1, 2, 3, 0, 1.5), ("a", 2, 3)])
def test_bad_move_messages_are_refused(args):
    with pytest.raises(MessageError):
        parse_command(Message("/move", args))


def test_pose_takes_an_optional_speed():
    assert parse_command(Message("/pose", ("home",))) == Pose("home", None)
    assert parse_command(Message("/pose", ("home", 0.5))) == Pose("home", 0.5)
    with pytest.raises(MessageError):
        parse_command(Message("/pose", ("home", 2)))


# Moving


def test_one_move_goes_all_the_way_and_stays():
    bridge, driver, clock = make_bridge()
    events(bridge)
    reply = move(bridge, 20, -65, 40)
    assert reply == "Moving to [20.0, -65.0, 40.0] cm at 5 cm/s"
    assert bridge.mode == "move" and bridge.snapshot()["busy"]
    seconds = until_idle(bridge, clock)
    assert dist(driver.tcp_pose()[:3], (0.2, -0.65, 0.4)) < 1e-4
    assert 4.0 < seconds < 6.0  # 20 cm at 5 cm/s, plus speeding up and slowing down
    assert "Arrived at [20.0, -65.0, 40.0] cm" in events(bridge)
    # Nothing pauses or moves afterwards, with no more messages.
    n = len(driver.setpoints)
    run(bridge, clock, 1.0)
    assert len(driver.setpoints) == n and bridge.mode == "idle"


def test_a_short_move_is_not_cut_short_by_the_watchdog():
    """The step 2 problem: one /target 3 cm away moved the arm 1.56 cm, then paused."""
    bridge, driver, clock = make_bridge()
    move(bridge, 3, -65, 40)
    until_idle(bridge, clock)
    assert driver.tcp_pose()[0] == pytest.approx(0.03, abs=1e-4)
    assert bridge.gate.stop_count == 0


def test_a_move_is_a_straight_line_under_the_caps():
    bridge, driver, clock = make_bridge()
    goal = (0.3, -0.85, 0.2)
    move(bridge, 30, -85, 20, 0, 1)
    until_idle(bridge, clock)
    limits = bridge.config.limits
    dt = bridge.config.servo.dt
    assert max(speeds(driver, dt)) <= limits.max_speed * 1.001
    box = bridge.gate.workspace
    line = sub(goal, START)
    for p in driver.setpoints:
        assert box.contains(p[:3], tol=1e-9)
        off = sub(p[:3], START)
        along = sum(a * b for a, b in zip(off, line)) / norm(line)
        sideways = math.sqrt(max(0.0, norm(off) ** 2 - along**2))
        assert sideways < 1e-6
    assert dist(driver.tcp_pose()[:3], goal) < 1e-4


@pytest.mark.parametrize("fraction", [None, 0.5, 1.0])
def test_move_speed_is_a_share_of_the_speed_cap(fraction):
    bridge, driver, clock = make_bridge()
    args = (30, -65, 40) if fraction is None else (30, -65, 40, 0, fraction)
    reply = move(bridge, *args)
    limits = bridge.config.limits
    cap = limits.approach_speed if fraction is None else fraction * limits.max_speed
    assert f"at {cap * 100:.0f} cm/s" in reply
    until_idle(bridge, clock)
    top = max(speeds(driver, bridge.config.servo.dt))
    assert cap * 0.95 < top <= cap * 1.001


def test_a_move_outside_the_box_is_held_to_it():
    bridge, driver, clock = make_bridge()
    reply = move(bridge, 0, -65, 200)
    assert reply.startswith("Moving to [0.0, -65.0, 65.0] cm") and "held to the box" in reply
    until_idle(bridge, clock)
    assert driver.tcp_pose()[2] == pytest.approx(0.65, abs=1e-4)
    assert max(p[2] for p in driver.setpoints) <= 0.65 + 1e-9


def test_millimetres_get_a_hint():
    bridge, driver, clock = make_bridge()
    reply = move(bridge, 0, -650, 400)
    assert "Was this in millimetres?" in reply


def test_a_move_turns_the_tool_and_waits_for_the_turn():
    bridge, driver, clock = make_bridge()
    move(bridge, 1, -65, 40, 30)
    assert any("The tool turns 30°" in t for t in events(bridge))
    until_idle(bridge, clock)
    assert bridge.snapshot()["angles"][0] == pytest.approx(math.radians(30), abs=1e-3)


def test_tool_angles_are_held_to_their_limits():
    bridge, driver, clock = make_bridge()
    reply = move(bridge, 0, -65, 40, 0, 60, 0)
    assert "tool angles held to 0°, 30°, 0°" in reply


# Stopping and handing over


def test_stop_ends_a_move_and_resume_does_not_carry_it_on():
    bridge, driver, clock = make_bridge()
    move(bridge, 30, -65, 40)
    run(bridge, clock, 1.0)
    bridge.handle(Message("/stop"))
    assert bridge.mode == "stopped"
    x = driver.tcp_pose()[0]
    assert 0.0 < x < 0.3
    assert bridge.handle(Message("/resume")).args[0] == "Resumed"
    run(bridge, clock, 2.0)
    assert driver.tcp_pose()[0] == pytest.approx(x, abs=1e-6)
    assert bridge.mode == "idle"


def test_a_window_stop_ends_a_move_and_only_the_window_resumes():
    bridge, driver, clock = make_bridge()
    move(bridge, 30, -65, 40)
    run(bridge, clock, 0.5)
    bridge.stop("Stop button")
    assert bridge.handle(Message("/resume")).args[0].startswith("Cannot resume")


def test_a_move_while_stopped_is_refused():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/stop"))
    assert move(bridge, 10, -65, 40) == "Cannot move: Stopped: Stop message"
    run(bridge, clock, 0.5)
    assert driver.setpoints == []


def test_a_protective_stop_during_a_move_latches():
    bridge, driver, clock = make_bridge()
    move(bridge, 30, -65, 40)
    run(bridge, clock, 0.5)
    driver.trigger_protective_stop()
    run(bridge, clock, 0.1)
    assert bridge.gate.latched and bridge.mode == "stopped"


def test_a_new_move_replaces_the_goal():
    bridge, driver, clock = make_bridge()
    move(bridge, 30, -65, 40)
    run(bridge, clock, 1.0)
    move(bridge, -10, -65, 40)
    until_idle(bridge, clock)
    assert driver.tcp_pose()[0] == pytest.approx(-0.1, abs=1e-4)
    assert max(speeds(driver, bridge.config.servo.dt)) <= bridge.config.limits.approach_speed * 1.001


def test_targets_take_over_from_a_move():
    bridge, driver, clock = make_bridge()
    move(bridge, 30, -65, 40)
    run(bridge, clock, 1.0)
    events(bridge)
    here = driver.tcp_pose()[:3]
    run(bridge, clock, 1.0, target=(here[0] * 100, -65, 40))
    assert bridge.mode == "follow"
    assert "The move gave way to /target messages" in events(bridge)
    run(bridge, clock, 0.5)  # targets stop: the watchdog pauses, as for any following
    assert bridge.mode == "paused"
    assert driver.tcp_pose()[0] < 0.3 - 0.05


def test_a_move_ends_following_and_needs_no_more_messages():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.5, target=(0, -65, 40))
    assert bridge.mode == "follow"
    move(bridge, 10, -65, 40)
    until_idle(bridge, clock)
    assert driver.tcp_pose()[0] == pytest.approx(0.1, abs=1e-4)
    assert bridge.gate.last_stop_reason == ""  # never paused


def test_the_window_gets_the_move_line():
    bridge, driver, clock = make_bridge()
    move(bridge, 20, -65, 40)
    run(bridge, clock, 0.2)
    m = bridge.snapshot()["move"]
    assert m["from"] == pytest.approx(list(START), abs=1e-4)
    assert m["to"] == pytest.approx([0.2, -0.65, 0.4])
    assert bridge.snapshot()["status_text"].startswith("Moving to [20.0, -65.0, 40.0] cm at 5 cm/s")
    until_idle(bridge, clock)
    assert bridge.snapshot()["move"] is None


def test_a_move_while_a_clip_plays_is_refused():
    bridge, driver, clock = make_bridge()
    bridge.save_pose("here")
    move(bridge, 10, -65, 40)
    until_idle(bridge, clock)
    bridge.handle(Message("/pose", ("here",)))
    assert bridge.player.active
    assert move(bridge, 0, -65, 40).startswith("Error: a clip is playing")


def test_pose_speed_sets_the_move_to_the_pose():
    bridge, driver, clock = make_bridge()
    bridge.save_pose("here")
    move(bridge, 20, -65, 40, 0, 1)
    until_idle(bridge, clock)
    dt = bridge.config.servo.dt
    for speed, cap in ((None, bridge.config.limits.approach_speed), (1, bridge.config.limits.max_speed)):
        driver.setpoints.clear()
        driver.joint_setpoints.clear()
        args = ("here",) if speed is None else ("here", speed)
        bridge.handle(Message("/pose", args))
        wait_ready(bridge)
        tick_until_idle(bridge, clock)
        assert dist(driver.tcp_pose()[:3], START) < 1e-3
        top = max(speeds_from_joints(bridge, driver, dt))
        assert top <= cap * 1.01
        if speed == 1:
            assert top > bridge.config.limits.approach_speed * 1.5  # faster than the default
        move(bridge, 20, -65, 40, 0, 1)
        until_idle(bridge, clock)


def speeds_from_joints(bridge, driver, dt):
    from ur_robot_bridge import kinematics

    pts = [kinematics.forward(q, bridge.config.tool.tcp_offset)[:3] for q in driver.joint_setpoints]
    return [dist(a, b) / dt for a, b in zip(pts, pts[1:])]
