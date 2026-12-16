"""The window's teaching tools: last messages, pose coordinates, Try a point,
and the box sent to senders."""

import asyncio
import json
import math

import aiohttp
import pytest

from ur_robot_bridge.messages import Message, parse_command, WorkspaceQuery
from ur_robot_bridge.servers import CONTROL_HEADER

from .test_bridge import make_bridge, run
from .test_servers import Running

CONTROL = {CONTROL_HEADER: "1"}


def recent(bridge):
    return bridge.snapshot()["recent"]


def test_messages_are_listed_newest_first_with_what_happened():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/move", (10, -65, 40)))
    bridge.handle(Message("/target", ("left", 0, 0)))
    rows = recent(bridge)
    assert rows[0]["address"] == "/target" and rows[0]["result"].startswith("Error:")
    assert rows[1]["address"] == "/move" and rows[1]["args"] == [10, -65, 40]
    assert rows[1]["result"].startswith("Moving to [10.0, -65.0, 40.0] cm")


def test_a_stream_of_targets_is_one_row_with_a_count():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 1.0, target=(0, -65, 40), every=1 / 30)
    rows = recent(bridge)
    assert len(rows) == 1
    assert rows[0]["count"] >= 29 and rows[0]["result"] == "Following"


def test_target_results_say_held_refused_and_ignored():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.3, target=(0, -65, 40))
    bridge.handle(Message("/target", (0, -65, 200)))  # above the box, and a jump
    assert recent(bridge)[0]["result"].startswith("Refused:")
    run(bridge, clock, 0.3, target=(0, -65, 40))
    bridge.handle(Message("/target", (0, -65, 42, 0, 50, 0)))
    assert "angles held to 0°, 30°, 0°" in recent(bridge)[0]["result"]
    run(bridge, clock, 1.0, target=(0, -65, 63))
    bridge.handle(Message("/target", (0, -65, 66)))
    assert "held to the box at [0.0, -65.0, 65.0] cm" in recent(bridge)[0]["result"]
    bridge.handle(Message("/stop"))
    bridge.handle(Message("/target", (0, -65, 40)))
    assert recent(bridge)[0]["result"].startswith("Ignored: Stopped")


def test_only_the_last_ten_are_kept():
    bridge, driver, clock = make_bridge()
    for i in range(15):
        bridge.handle(Message("/gripper", (i / 20,)))
    assert len(recent(bridge)) == 10


def test_saved_poses_carry_where_they_end_and_their_angles():
    from ur_robot_bridge.rotation import quat_from_rotvec, rotvec_from_quat, tool_orientation

    bridge, driver, clock = make_bridge()
    base = quat_from_rotvec(bridge.config.tool.orientation)
    turned = rotvec_from_quat(tool_orientation(base, math.radians(30), 0.0, math.radians(10)))
    driver.move_by_hand((0.1, -0.6, 0.35, *turned))
    bridge.save_pose("corner")
    item = next(i for i in bridge.snapshot()["clips"]["saved"] if i["name"] == "corner")
    assert item["end"][:3] == pytest.approx([0.1, -0.6, 0.35], abs=1e-4)
    assert [math.degrees(a) for a in item["angles"]] == pytest.approx([30, 0, 10], abs=0.1)


def test_workspace_query_answers_in_cm():
    bridge, driver, clock = make_bridge()
    assert isinstance(parse_command(Message("/workspace", ())), WorkspaceQuery)
    reply = bridge.handle(Message("/workspace", ()))
    assert reply.address == "/workspace"
    assert reply.args == (-40.0, -90.0, 15.0, 40.0, -40.0, 65.0)


def test_websocket_senders_get_the_box_on_connect():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            async with s.ws_connect(r.ws_url) as ws:
                first = json.loads((await ws.receive(timeout=2)).data)
        assert first == {"address": "/workspace", "args": [-40.0, -90.0, 15.0, 40.0, -40.0, 65.0]}

    asyncio.run(go())


def test_try_a_point_sends_a_move_marked_as_from_the_window():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            url = f"http://127.0.0.1:{r.config.ports.http}/api/move"
            async with s.post(url, headers=CONTROL, json={"args": [5, -65, 40]}) as resp:
                body = await resp.json()
            assert body["ok"] and body["status"].startswith("Moving to [5.0, -65.0, 40.0] cm")
            row = r.bridge.snapshot()["recent"][0]
            assert row["source"] == "window" and row["address"] == "/move"
            for bad in ({"args": "5 -65 40"}, {"args": [5, -65, True]}, {}):
                async with s.post(url, headers=CONTROL, json=bad) as resp:
                    assert resp.status == 400
            async with s.post(url, headers=CONTROL, json={"args": [5, -65]}) as resp:
                assert not (await resp.json())["ok"]
            async with s.post(url, headers={**CONTROL, "Origin": "http://localhost:8000"}, json={"args": [5, -65, 40]}) as resp:
                assert resp.status == 403  # not from a student's page
            r.bridge.stop("Stop button")
            async with s.post(url, headers=CONTROL, json={"args": [5, -65, 40]}) as resp:
                body = await resp.json()
            assert not body["ok"] and body["status"].startswith("Cannot move: Stopped")

    asyncio.run(go())
