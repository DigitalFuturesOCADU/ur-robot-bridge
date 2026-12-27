"""Preview: what a clip or pose would do, drawn before anything moves."""

import asyncio

import aiohttp
import pytest

from ur_robot_bridge import kinematics
from ur_robot_bridge.clips import ClipError
from ur_robot_bridge.driver.fake import SEED_Q
from ur_robot_bridge.messages import Message
from ur_robot_bridge.modes.clips import PREVIEW_FRAMES, PlayState, pose_clip
from ur_robot_bridge.vec import dist

from .test_bridge import make_bridge, run
from .test_clips import DOWN, TCP, sweep_clip, tick_until_idle, wait_ready
from .test_window_api import CONTROL, Running, url


def saved_bridge(clip, **sections):
    bridge, driver, clock = make_bridge(**sections)
    bridge.store.save(clip, replace=False)
    return bridge, driver, clock


def test_preview_is_the_motion_play_then_makes():
    bridge, driver, clock = saved_bridge(sweep_clip(dx=0.15, z=0.45))
    plan = bridge.preview("sweep", 0.8)
    assert driver.setpoints == [] and bridge.mode == "idle"  # nothing moved
    bridge.handle(Message("/clip/play", ("sweep", 0.8)))
    wait_ready(bridge)
    player = bridge.player
    approach, play = list(player._approach), list(player._play)
    assert plan["approach_seconds"] == pytest.approx(len(approach) * bridge.gate.dt, abs=0.01)
    assert plan["seconds"] == pytest.approx((len(approach) + len(play)) * bridge.gate.dt, abs=0.01)
    assert plan["speed"] == pytest.approx(player.speed, abs=1e-3)
    tips = [kinematics.position(q, TCP) for q in (*approach, *play)]
    for frame in plan["frames"][1:]:
        i = round(frame["t"] / bridge.gate.dt) - 1
        assert dist(frame["arm"][-1], tips[i]) < 2e-4
    top = max(dist(a, b) for a, b in zip(tips, tips[1:])) / bridge.gate.dt
    assert plan["top_speed"] == pytest.approx(top, abs=1e-3)
    assert plan["top_speed"] <= bridge.config.limits.max_speed + 1e-3


def test_preview_of_a_pose_and_of_where_the_arm_already_is():
    bridge, driver, clock = make_bridge()
    bridge.save_pose("here")
    plan = bridge.preview("here")
    assert plan["kind"] == "pose" and plan["seconds"] == 0 and len(plan["frames"]) == 1
    pose = (0.2, -0.6, 0.3, *DOWN)
    bridge.store.save(pose_clip("side", kinematics.inverse_near(pose, SEED_Q, TCP), pose, bridge.config), replace=False)
    plan = bridge.preview("side")
    assert plan["seconds"] == plan["approach_seconds"] > 0
    assert plan["frames"][-1]["arm"][-1] == pytest.approx(pose[:3], abs=1e-3)
    assert plan["top_speed"] <= bridge.config.limits.approach_speed + 1e-3
    assert plan["clearance_part"] == "gripper"


def test_preview_works_while_stopped_and_does_not_resume():
    bridge, driver, clock = saved_bridge(sweep_clip())
    bridge.stop("Stop button")
    assert bridge.preview("sweep")["seconds"] > 0
    assert bridge.gate.latched and driver.setpoints == []


def test_preview_refuses_what_play_would_refuse():
    bridge, driver, clock = make_bridge(limits={"box_min": [-40.0, -90.0, 6.0]})
    bridge.store.save(sweep_clip("low", z=0.10), replace=False)
    with pytest.raises(ClipError, match="too close to the table"):
        bridge.preview("low")
    bridge.store.save(sweep_clip("wide", dx=0.5), replace=False)
    with pytest.raises(ClipError, match="leaves the workspace box"):
        bridge.preview("wide")
    for name, speed, why in (("nothing", 1.0, "nothing"), ("low", 0.0, "above 0"), ("low", 1.5, "at most 1"), ("../x", 1.0, "Names use")):
        with pytest.raises(ClipError, match=why):
            bridge.preview(name, speed)
    assert driver.setpoints == []


def test_no_preview_while_the_arm_moves_or_records():
    bridge, driver, clock = saved_bridge(sweep_clip())
    run(bridge, clock, 0.5, target=(5, -65, 40))
    with pytest.raises(ClipError, match="once it is still"):
        bridge.preview("sweep")
    run(bridge, clock, 1.0)  # the targets stop, so the arm pauses
    assert bridge.preview("sweep")["frames"]
    bridge.play("sweep")
    assert bridge.player.state is not PlayState.IDLE
    with pytest.raises(ClipError, match="once it is still"):
        bridge.preview("sweep")
    wait_ready(bridge)
    tick_until_idle(bridge, clock)


def test_a_long_clip_keeps_its_preview_small():
    bridge, driver, clock = saved_bridge(sweep_clip(seconds=30.0, rate=25.0))
    frames = bridge.preview("sweep", 0.5)["frames"]
    assert 100 < len(frames) <= PREVIEW_FRAMES + 2
    assert [f["t"] for f in frames] == sorted(f["t"] for f in frames)


def test_the_window_asks_for_a_preview_and_other_pages_cannot():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            r.bridge.save_pose("home")

            async def post(body, headers=CONTROL):
                async with s.post(url(r, "/api/clip/preview"), headers=headers, json=body) as resp:
                    return resp.status, await resp.json() if resp.status != 403 else None

            status, body = await post({"name": "home"})
            assert status == 200 and body["ok"] and body["preview"]["name"] == "home"
            assert body["status"] == 'Preview of "home". The arm has not moved'
            status, body = await post({"name": "gone"})
            assert not body["ok"] and "preview" not in body
            assert (await post({"name": "home", "speed": "fast"}))[0] == 400
            assert (await post({"name": "home"}, {**CONTROL, "Origin": "http://localhost:8000"}))[0] == 403
            assert (await post({"name": "home"}, {}))[0] == 403

    asyncio.run(go())
