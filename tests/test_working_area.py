"""The working area: a box inside the config's box, set while the bridge runs.

It can only be the full box or smaller. The window can make it larger again,
up to the full box. A sender can only make it smaller than what the window set.
"""

import asyncio
import json

import aiohttp
import pytest

from ur_robot_bridge.clips import ClipError, check_clip
from ur_robot_bridge.limits import MotionGate
from ur_robot_bridge.messages import Message, MessageError, WorkspaceReset, WorkspaceSet, parse_command
from ur_robot_bridge.window_api import WindowApi

from .conftest import make_config
from .test_bridge import make_bridge
from .test_clips import tick_until_idle, wait_ready
from .test_look import stream
from .test_move import move, until_idle
from .test_servers import Running

# A smaller area around where the fake tool starts, at [0, -65, 40] cm.
SMALL = [-20, -80, 25, 20, -50, 55]


def area(bridge):
    return bridge.gate.workspace.min, bridge.gate.workspace.max


def cm_area(bridge):
    lo, hi = area(bridge)
    return [round(v * 100, 3) for v in (*lo, *hi)]


def reply_text(reply):
    return str(reply.args[0])


def set_area(bridge, corners):
    """Send /workspace/set, and return what the bridge did, in words."""
    bridge.handle(Message("/workspace/set", corners))
    return bridge.snapshot()["recent"][0]["result"]


# Messages


def test_area_messages_parse_in_centimetres():
    assert parse_command(Message("/workspace/set", SMALL)) == WorkspaceSet((-0.2, -0.8, 0.25), (0.2, -0.5, 0.55))
    assert parse_command(Message("/workspace/reset", [])) == WorkspaceReset()
    for bad in ([1, 2, 3], ["a", 0, 0, 1, 1, 1], [0, 0, 0, 1, 1, 1, 1]):
        with pytest.raises(MessageError):
            parse_command(Message("/workspace/set", bad))
    with pytest.raises(MessageError):
        parse_command(Message("/workspace/reset", [1]))


# Setting it


def test_a_sender_makes_the_area_smaller_and_gets_it_back():
    bridge, driver, clock = make_bridge()
    reply = bridge.handle(Message("/workspace/set", SMALL))
    assert reply.address == "/workspace"
    assert list(reply.args) == pytest.approx(SMALL)
    assert cm_area(bridge) == pytest.approx(SMALL)
    assert bridge.handle(Message("/workspace", [])).args == reply.args
    snap = bridge.snapshot()["workspace"]
    assert not snap["is_full"] and snap["full"]["max"][2] == pytest.approx(0.65)
    assert any("Working area from" in m.args[0] for m in bridge.status_updates())


def test_corners_may_come_in_any_order():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/workspace/set", [20, -50, 55, -20, -80, 25]))
    assert cm_area(bridge) == pytest.approx(SMALL)


def test_the_area_is_never_larger_than_the_full_box():
    bridge, driver, clock = make_bridge()
    ok, text = bridge.set_working_area((-1.0, -1.0, 0.0), (1.0, 0.0, 1.0), by_window=True)
    assert ok and text == "Working area is the full box, held to the full box"
    assert cm_area(bridge) == pytest.approx([-40, -90, 15, 40, -40, 65])
    with pytest.raises(ValueError):
        bridge.gate.set_working_area((-0.5, -0.8, 0.2), (0.2, -0.5, 0.5))


def test_a_sender_cannot_widen_what_the_window_set():
    bridge, driver, clock = make_bridge()
    api = WindowApi(bridge)
    assert api.set_working_area(SMALL)["ok"]
    reply = bridge.handle(Message("/workspace/set", [-40, -90, 15, 40, -40, 65]))
    assert list(reply.args) == pytest.approx(SMALL)  # replied with the area as it is now
    assert bridge.snapshot()["recent"][0]["result"].endswith("held to the area set in the window")
    # A sender's reset comes back to the window's area, not the full box.
    bridge.handle(Message("/workspace/set", [-10, -70, 30, 10, -60, 50]))
    bridge.handle(Message("/workspace/reset", []))
    assert cm_area(bridge) == pytest.approx(SMALL)
    # The window's Full box makes it the full box.
    assert api.full_working_area() == {"ok": True, "status": "Working area is the full box"}
    assert bridge.snapshot()["workspace"]["is_full"]
    assert bridge.snapshot()["recent"][0]["source"] == "window"


def test_the_area_is_refused_while_moving_too_small_or_without_the_tool():
    bridge, driver, clock = make_bridge()
    too_small = set_area(bridge, [0, -70, 30, 3, -60, 50])
    assert too_small.startswith("Cannot set the working area: it must be at least 5 cm")
    away = set_area(bridge, [10, -80, 20, 40, -50, 60])
    assert away.startswith("Cannot set the working area: the tool is at [0.0, -65.0, 40.0] cm, outside it")
    assert move(bridge, 10, -65, 40).startswith("Moving to")
    bridge.tick()
    moving = set_area(bridge, SMALL)
    assert moving.startswith("Cannot set the working area while the arm moves")
    until_idle(bridge, clock)
    assert set_area(bridge, SMALL).startswith("Working area")
    assert bridge.snapshot()["workspace"]["is_full"] is False


def test_a_held_object_must_fit_the_new_area():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/look/axis", ["+z", 20]))  # end at 20 cm, tool at 40
    text = set_area(bridge, [-20, -80, 25, 20, -50, 55])
    assert text.startswith("Cannot set the working area: the held object's end")


# Motion keeps to it


def test_targets_and_moves_are_held_to_the_smaller_area():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/workspace/set", SMALL))
    stream(bridge, clock, 6.0, "/target", [35, -65, 40], every=1 / 60)
    assert driver.tcp_pose()[0] == pytest.approx(0.2, abs=1e-3)
    assert all(p[0] <= 0.2 + 1e-9 for p in driver.setpoints)
    bridge.handle(Message("/stop"))
    bridge.handle(Message("/resume"))
    assert "held to the box" in move(bridge, 0, -65, 10)
    until_idle(bridge, clock)
    assert driver.tcp_pose()[2] == pytest.approx(0.25, abs=1e-3)


def test_a_smaller_area_does_not_turn_the_lamp():
    # The lamp's swing is measured from the full box's centre, so an area off
    # to one side that still holds the pose gives the same pose.
    bridge, driver, clock = make_bridge()
    stream(bridge, clock, 10.0, "/look", [5, -70, 6, 30])
    before = driver.tcp_pose()
    bridge.handle(Message("/stop"))
    bridge.handle(Message("/resume"))
    x, y, z = (v * 100 for v in before[:3])
    reply = set_area(bridge, [x - 3, y - 3, z - 3, x + 30, y + 20, z + 10])
    assert reply.startswith("Working area"), reply
    stream(bridge, clock, 6.0, "/look", [5, -70, 6, 30])
    assert driver.tcp_pose() == pytest.approx(before, abs=2e-3)


def test_look_is_held_to_the_smaller_area():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/workspace/set", [-20, -80, 30, 20, -50, 55]))
    result = stream(bridge, clock, 12.0, "/look", [5, -70, 6, 25])
    assert "held to the box" in result
    assert driver.tcp_pose()[2] == pytest.approx(0.30, abs=1e-3)


def test_a_pose_outside_the_area_is_refused_and_says_so():
    bridge, driver, clock = make_bridge()
    assert move(bridge, 30, -65, 40).startswith("Moving to")
    until_idle(bridge, clock)
    assert bridge.save_pose("side").startswith("Saved")
    assert move(bridge, 0, -65, 40).startswith("Moving to")
    until_idle(bridge, clock)
    bridge.handle(Message("/workspace/set", SMALL))
    clip = bridge.store.load("side")
    with pytest.raises(ClipError, match="leaves the working area"):
        check_clip(clip, bridge.config, bridge.gate.workspace)
    check_clip(clip, bridge.config)  # still fine against the full box
    reply = bridge.handle(Message("/pose", ["side"]))
    wait_ready(bridge)
    tick_until_idle(bridge, clock)
    texts = [reply_text(reply)] + [m.args[0] for m in bridge.status_updates()]
    assert any("leaves the working area" in t for t in texts), texts
    assert driver.tcp_pose()[0] == pytest.approx(0.0, abs=1e-3)


def test_the_gate_refuses_a_setpoint_outside_the_area():
    config = make_config()
    from ur_robot_bridge.driver.fake import FakeDriver

    gate = MotionGate(FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0)), config)
    gate.connect()
    gate.set_working_area((-0.2, -0.8, 0.25), (0.2, -0.5, 0.401))
    p, o = gate.begin()
    from ur_robot_bridge.limits import MotionRefused

    with pytest.raises(MotionRefused, match="outside the workspace box"):
        z, v = p[2], 0.0
        for _ in range(200):
            v += 4e-6
            z += v
            gate.servo_to((0.0, -0.65, z), o)


def test_websocket_senders_get_the_working_area_on_connect():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as session:
            r.bridge.handle(Message("/workspace/set", SMALL))
            async with session.ws_connect(r.ws_url) as ws:
                first = json.loads((await ws.receive(timeout=2)).data)
        assert first["address"] == "/workspace"
        assert first["args"] == pytest.approx(SMALL)

    asyncio.run(go())


def test_the_area_resets_when_the_bridge_starts():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/workspace/set", SMALL))
    again, _, _ = make_bridge()
    assert again.snapshot()["workspace"]["is_full"]
