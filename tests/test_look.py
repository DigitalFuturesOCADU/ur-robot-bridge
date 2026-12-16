"""/look and /look/axis on the fake robot, and a held object's end held to the box.

The geometry itself is tested in test_look_geometry.py.
"""

import math

import pytest

from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.limits import END_MARGIN, MotionGate, MotionProfile, MotionRefused
from ur_robot_bridge.look import WRIST_MARGIN, LookSetting, _around, _closest_on_arc, looks_at
from ur_robot_bridge.messages import Look, LookAxis, Message, MessageError, parse_command
from ur_robot_bridge.rotation import quat_from_rotvec, rotate

from .conftest import make_config
from .test_bridge import make_bridge
from .test_clips import sweep_clip, tick_until_idle, wait_ready

TABLE_POINT = (5, -70, 6)  # cm, an object on the table


def stream(bridge, clock, seconds, address, args, every=1 / 30):
    """Send a message at a steady rate while the servo loop runs. Returns the last result."""
    dt = bridge.config.servo.dt
    next_send, end, result = clock.t, clock.t + seconds, None
    while clock.t < end:
        if clock.t >= next_send:
            bridge.handle(Message(address, list(args)))
            result = bridge.snapshot()["recent"][0]["result"]
            next_send += every
        bridge.tick()
        clock.t += dt
    return result


def tool(driver):
    pose = driver.tcp_pose()
    return tuple(pose[:3]), quat_from_rotvec(tuple(pose[3:]))


# Messages


def test_look_messages_parse_in_centimetres_and_degrees():
    assert parse_command(Message("/look", [0, -70, 6, 30])) == Look((0.0, -0.7, 0.06), 0.3, 0.0)
    assert parse_command(Message("/look", [0, -70, 6, 30, 90])).roll == pytest.approx(math.pi / 2)
    assert parse_command(Message("/look/axis", ["-y", 12])) == LookAxis("-y", 0.12)
    assert parse_command(Message("/look/axis", ["X"])) == LookAxis("+x", None)


@pytest.mark.parametrize(
    "address, args",
    [("/look", [0, -70, 6]), ("/look", [0, -70, 6, -1]), ("/look", [0, -70, "a", 30]),
     ("/look/axis", ["+w"]), ("/look/axis", [1]), ("/look/axis", ["+z", -2])],
)
def test_bad_look_messages_are_refused(address, args):
    with pytest.raises(MessageError):
        parse_command(Message(address, args))


# Looking


def test_streamed_look_reaches_and_points_at_the_look_point():
    bridge, driver, clock = make_bridge()
    result = stream(bridge, clock, 12.0, "/look", [*TABLE_POINT, 30])
    assert result.startswith("Looking")
    position, orientation = tool(driver)
    point = tuple(v / 100 for v in TABLE_POINT)
    assert looks_at(position, orientation, LookSetting(), point) < math.radians(0.5)
    assert math.dist(position, point) == pytest.approx(0.30, abs=0.005)
    assert position[2] > 0.2  # above the table, looking down at the object
    assert not bridge.gate.latched
    assert bridge.snapshot()["status_text"].startswith("Looking")


def test_a_look_stream_that_stops_pauses_like_targets():
    bridge, driver, clock = make_bridge()
    stream(bridge, clock, 3.0, "/look", [*TABLE_POINT, 30])
    stream(bridge, clock, 1.0, "/workspace", [])  # no looks for a second
    assert bridge.mode == "paused"


def test_looking_at_a_person_beside_the_table_is_held_and_says_so():
    bridge, driver, clock = make_bridge()
    result = stream(bridge, clock, 15.0, "/look", [150, -65, 30, 40])
    assert "held to the box" in result
    assert not bridge.gate.latched
    position, orientation = tool(driver)
    assert looks_at(position, orientation, LookSetting(), (1.5, -0.65, 0.3)) < math.radians(1)


def test_a_sideways_axis_looks_instead():
    bridge, driver, clock = make_bridge()
    assert bridge.handle(Message("/look/axis", ["+x"])).args[0] == "Look axis +x, object 0 cm"
    stream(bridge, clock, 15.0, "/look", [0, -100, 50, 30])
    position, orientation = tool(driver)
    assert looks_at(position, orientation, LookSetting("+x"), (0.0, -1.0, 0.5)) < math.radians(1)
    assert not bridge.gate.latched


def test_a_look_point_jump_is_refused_like_a_target_jump():
    bridge, driver, clock = make_bridge()
    stream(bridge, clock, 8.0, "/look", [*TABLE_POINT, 30])
    bridge.handle(Message("/look", [40, -90, 6, 30]))
    assert bridge.snapshot()["recent"][0]["result"].startswith("Refused: Jump of")


def test_looks_are_ignored_while_a_clip_plays():
    bridge, driver, clock = make_bridge()
    bridge.store.save(sweep_clip("wave"), replace=False)
    bridge.handle(Message("/clip/play", ["wave"]))
    wait_ready(bridge)
    bridge.handle(Message("/look", [*TABLE_POINT, 30]))
    assert bridge.snapshot()["recent"][0]["result"].startswith("Ignored")


def test_the_window_sees_the_look():
    bridge, driver, clock = make_bridge()
    stream(bridge, clock, 0.5, "/look", [*TABLE_POINT, 30, 20])
    look = bridge.snapshot()["look"]
    assert look["axis"] == "+z" and look["length"] == 0.0 and look["pivot_height"] == 0.9
    assert look["last"]["point"] == [0.05, -0.7, 0.06] and look["last"]["distance"] == 0.3
    assert set(bridge.snapshot()["target"]["axes"]) == {"x", "y", "z"}


# The held object


def test_object_length_is_refused_while_moving_or_where_it_would_not_fit():
    bridge, driver, clock = make_bridge()
    stream(bridge, clock, 0.3, "/target", [10, -65, 40])
    assert bridge.handle(Message("/look/axis", ["+z", 10])).args[0].startswith("Cannot change")
    bridge.handle(Message("/stop"))
    bridge.handle(Message("/resume"))
    # The tool is 25 cm above the box floor, so a 30 cm stick pointing down would poke through it.
    assert bridge.handle(Message("/look/axis", ["+z", 30])).args[0].startswith("Cannot set the object length")
    assert bridge.handle(Message("/look/axis", ["+z", 20])).args[0] == "Look axis +z, object 20 cm"


def test_targets_keep_a_held_object_inside_the_box():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/look/axis", ["+z", 20]))
    result = stream(bridge, clock, 10.0, "/target", [0, -65, 15])  # the box floor
    assert "held to the box" in result
    position, orientation = tool(driver)
    end = tuple(p + o for p, o in zip(position, rotate(orientation, (0.0, 0.0, 0.2))))
    assert end[2] == pytest.approx(0.15 + END_MARGIN, abs=2e-4)
    assert not bridge.gate.latched


def test_a_move_keeps_a_held_object_inside_the_box():
    from .test_move import move, until_idle

    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/look/axis", ["+z", 20]))
    assert "held to the box" in move(bridge, 0, -65, 15)
    until_idle(bridge, clock)
    assert driver.tcp_pose()[2] == pytest.approx(0.35 + END_MARGIN, abs=2e-4)


def test_the_gate_stops_a_setpoint_that_puts_the_object_outside():
    config = make_config()
    driver = FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))
    gate = MotionGate(driver, config)
    gate.connect()
    gate.set_object((0.0, 0.0, 0.2))
    p, o = gate.begin()  # the tool at 40 cm, the object's end at 20 cm
    z, v = p[2], 0.0
    with pytest.raises(MotionRefused, match="held object's end"):
        for _ in range(200):
            v += 4e-6  # speeding up downward, within the acceleration cap
            z -= v
            gate.servo_to((0.0, -0.65, z), o)
    assert gate.latched


def test_a_clip_that_would_put_the_object_outside_is_refused():
    bridge, driver, clock = make_bridge()
    bridge.store.save(sweep_clip("low", z=0.2), replace=False)  # tool 5 cm above the floor
    bridge.gate.set_object((0.0, 0.0, 0.1))  # a 10 cm stick pointing down
    reply = bridge.handle(Message("/clip/play", ["low"]))
    wait_ready(bridge)
    tick_until_idle(bridge, clock)
    texts = [reply.args[0]] + [m.args[0] for m in bridge.status_updates()]
    assert any("held object's end" in t for t in texts), texts
    assert driver.joint_setpoints == []


# Sweeps. A sender moves the look point smoothly for a while, as a sketch would.


def sweep(bridge, clock, path, seconds, watch=None):
    """Send path(t) as /look at 30 a second while the servo loop runs."""
    dt, next_send = bridge.config.servo.dt, 0.0
    for i in range(int(seconds / dt)):
        t = i * dt
        if t >= next_send:
            bridge.handle(Message("/look", path(t)))
            next_send += 1 / 30
        bridge.tick()
        clock.t += dt
        if watch:
            watch()
        assert not bridge.gate.latched, f"Stopped at {t:.2f} s: {bridge.gate.latch_reason}"


def heads(t):
    """Heads of people standing round the table, swept from one side to the other."""
    return [150 * math.sin(t / 4), -120 * abs(math.cos(t / 4)) - 30, 140, 60]


def table_sweep(t):
    return [30 * math.sin(t / 3), -70 + 15 * math.cos(t / 4), 6, 25]


def test_looking_round_at_people_keeps_the_wrist_off_its_dead_spot():
    # Looking sideways at heads points the flange along the shoulder's axis,
    # where wrist 2 is at 0 and wrists 1 and 3 must spin. The aim keeps off it.
    bridge, driver, clock = make_bridge()
    lowest = [math.pi]

    def watch():
        lowest[0] = min(lowest[0], abs(math.sin(driver.joint_positions()[4])))

    sweep(bridge, clock, heads, 20.0, watch)
    assert math.asin(lowest[0]) > math.radians(15)


def test_a_held_object_stays_in_the_box_while_it_swings():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/look/axis", ["+z", 20]))
    lowest = [1.0]

    def watch():
        position, orientation = tool(driver)
        lowest[0] = min(lowest[0], position[2] + rotate(orientation, (0.0, 0.0, 0.2))[2])

    sweep(bridge, clock, table_sweep, 20.0, watch)
    assert lowest[0] >= bridge.config.limits.box_min[2] - 1e-6


@pytest.mark.parametrize("axis", ["+x", "-z"])
def test_other_axes_sweep_without_stopping(axis):
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/look/axis", [axis, 15]))
    sweep(bridge, clock, heads, 12.0)


def test_a_turn_that_would_cut_across_the_dead_spot_goes_round_it():
    shoulder = (1.0, 0.0, 0.0)
    left, right = (0.5, 0.866, 0.0), (0.5, -0.866, 0.0)  # either side, 30 degrees off it
    assert _closest_on_arc(left, right, shoulder) == pytest.approx(0.0, abs=1e-9)
    step = _around(left, right, shoulder)
    assert step is not None
    assert _closest_on_arc(left, step, shoulder) >= WRIST_MARGIN
    # A turn that stays clear needs no help.
    assert _around((0.0, 0.0, -1.0), (0.0, 0.7, -0.7), shoulder) is None


def test_the_profile_brings_a_setpoint_back_inside_bounds_that_moved():
    profile = MotionProfile(0.5, ((-1.0, -1.0, 0.2), (1.0, 1.0, 1.0)))
    profile.reset((0.0, 0.0, 0.19))  # just below the floor, after the floor rose
    for _ in range(500):
        profile.step((0.0, 0.0, 0.0), 0.25, 0.004)
    assert profile.position[2] == pytest.approx(0.2, abs=1e-6)
