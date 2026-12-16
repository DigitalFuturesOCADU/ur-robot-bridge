import math

import pytest

from ur_robot_bridge.messages import (
    ClipPlay,
    ClipStop,
    Message,
    MessageError,
    Pose,
    Resume,
    Stop,
    Target,
    from_json,
    parse_command,
    state_message,
    to_json,
)


def test_target_arrives_in_cm_and_becomes_metres():
    t = parse_command(Message("/target", (12.5, -65, 40)))
    assert t == Target((0.125, -0.65, 0.4))
    assert t.angles is None


def test_target_angles_arrive_in_degrees_and_become_radians():
    t = parse_command(Message("/target", (0, -65, 40, 90)))
    assert t.angles == pytest.approx((math.pi / 2, 0.0, 0.0))
    t = parse_command(Message("/target", (0, -65, 40, -45, 10, -20)))
    assert t.angles == pytest.approx(tuple(math.radians(d) for d in (-45, 10, -20)))


@pytest.mark.parametrize(
    "args",
    [(0.5, 0.5), (0.5, 0.5, 0.5, 10, 0), (0.5, 0.5, 0.5, 1, 2, 3, 4), (0.5, 0.5, 0.5, "a"), ("a", 0.5, 0.5), (True, 0.5, 0.5), (math.nan, 0.5, 0.5), (None, 0, 0)],
)
def test_bad_targets(args):
    with pytest.raises(MessageError):
        parse_command(Message("/target", args))


def test_pose_and_clips():
    assert parse_command(Message("/pose", ("home",))) == Pose("home")
    assert parse_command(Message("/clip/play", ("wave", 0.5))) == ClipPlay("wave", 0.5)
    assert parse_command(Message("/clip/play", ("wave",))) == ClipPlay("wave", 1.0)
    assert parse_command(Message("/clip/stop")) == ClipStop()


@pytest.mark.parametrize("speed", [0, -0.5, 1.5])
def test_clip_speed_range(speed):
    with pytest.raises(MessageError, match="speed"):
        parse_command(Message("/clip/play", ("wave", speed)))


def test_names_must_be_text():
    with pytest.raises(MessageError):
        parse_command(Message("/pose", (3,)))
    with pytest.raises(MessageError):
        parse_command(Message("/pose", ("x" * 100,)))


def test_stop_and_resume():
    assert parse_command(Message("/stop")) == Stop()
    assert parse_command(Message("/resume")) == Resume()
    with pytest.raises(MessageError, match="no arguments"):
        parse_command(Message("/stop", (1,)))


def test_unknown_address():
    with pytest.raises(MessageError, match="Unknown"):
        parse_command(Message("/arm/a/target", (0.5, 0.5, 0.5)))


def test_json_round_trip():
    msg = from_json('{"address": "/target", "args": [0.1, 0.2, 0.3]}')
    assert msg == Message("/target", (0.1, 0.2, 0.3))
    assert from_json(to_json(msg)) == msg


def test_json_args_default_to_empty():
    assert from_json('{"address": "/stop"}') == Message("/stop", ())


@pytest.mark.parametrize(
    "text",
    ["not json", "[1, 2]", '{"args": []}', '{"address": "target"}', '{"address": "/t", "args": 3}', "x" * 5000],
)
def test_bad_json(text):
    with pytest.raises(MessageError):
        from_json(text)


def test_state_message():
    # Metres and radians in, centimetres and degrees out.
    msg = state_message((0.123456789, -0.65, 0.4), "follow", True)
    assert msg == Message("/state", (12.35, -65.0, 40.0, "follow", 1, 0.0, 0.0, 0.0))
    msg = state_message((0.0, -0.65, 0.4), "follow", False, (math.pi / 2, 0.1, -0.1))
    assert msg.args[5:] == (90.0, 5.73, -5.73)
