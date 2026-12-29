"""The station twin's live gripper display, against the bridge with its fake gripper.

The script runs inside Blender, so a stand-in for Blender's bpy module is used
here. The rig itself is checked in Blender by tools/station-twin/check_gripper.py.
"""

import asyncio
import importlib.util
import sys
import types
from pathlib import Path

import pytest

from ur_robot_bridge.bridge import Bridge
from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.gripper import MODELS, FakeGripper
from ur_robot_bridge.servers import Servers

from .test_servers import make_config_with_free_ports

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "station-twin" / "gripper_live.py"


class Body(dict):
    """Stands in for the gripper object and its custom properties."""

    tagged = 0

    def update_tag(self):
        self.tagged += 1


@pytest.fixture
def script(monkeypatch):
    bpy = types.ModuleType("bpy")
    bpy.types = types.SimpleNamespace(Operator=object, Panel=object)
    bpy.body = Body(amount=0.0)
    bpy.data = types.SimpleNamespace(objects={"Gripper_Robotiq_2F-140": bpy.body})
    bpy.context = types.SimpleNamespace(window_manager=types.SimpleNamespace(windows=[]))
    monkeypatch.setitem(sys.modules, "bpy", bpy)
    spec = importlib.util.spec_from_file_location("gripper_live", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


class Running:
    def __init__(self, gripper=True):
        self.config = make_config_with_free_ports()
        self.gripper = FakeGripper(MODELS["2F-140"]) if gripper else None
        self.bridge = Bridge(self.config, FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0)), gripper=self.gripper)
        self.servers = Servers(self.bridge, self.config)
        self.handled = []
        handle = self.bridge.handle
        self.bridge.handle = lambda msg, **kw: (self.handled.append(msg), handle(msg, **kw))[1]

    async def __aenter__(self):
        self.bridge.start()
        await self.servers.start()
        return self

    async def __aexit__(self, *exc):
        self.bridge.stop("test over")
        await self.servers.stop()
        self.bridge.shutdown()

    @property
    def address(self):
        return "127.0.0.1", self.config.ports.http


async def until(condition, timeout=5.0):
    async with asyncio.timeout(timeout):
        while not condition():
            await asyncio.sleep(0.02)


def follow(script, address):
    live = script.Live()
    live.listener = script.Listener(address)
    return live


def test_the_fingers_follow_the_bridge(script):
    async def run():
        async with Running() as r:
            live = follow(script, r.address)
            try:
                await until(live.listener.hearing)
                seen = set()
                r.bridge.gripper_move(0.6)

                def arrived():
                    live.tick()
                    seen.add(round(script.bpy.body["amount"], 2))
                    return script.bpy.body["amount"] == pytest.approx(0.6, abs=0.002)

                await until(arrived)
                assert len(seen) > 5, "the fingers should move there, not jump"
                # The bridge can still say "moving" when the fingers are nearly there.
                await until(lambda: live.tick() and "still" in live.status()[0])
                assert script.bpy.body.tagged > 5
            finally:
                await asyncio.to_thread(live.stop)

    asyncio.run(run())


def test_it_never_sends_the_bridge_a_message(script):
    async def run():
        async with Running() as r:
            live = follow(script, r.address)
            await until(live.listener.hearing)
            script.bpy.body["amount"] = 0.4   # as a student dragging the slider
            for _ in range(10):
                live.tick()
                await asyncio.sleep(0.03)
            await asyncio.to_thread(live.stop)
            assert r.handled == []
            assert r.gripper.moves == [] and r.gripper.holds == 0

    asyncio.run(run())


def test_it_shows_a_held_object(script):
    async def run():
        async with Running() as r:
            r.gripper.object_at = 0.3
            live = follow(script, r.address)
            try:
                r.bridge.gripper_move(1.0)
                await until(lambda: live.listener.state is not None and live.listener.state[1])
                live.tick()
                assert script.bpy.body["amount"] == pytest.approx(0.3, abs=0.002)
                assert "holding" in live.status()[0]
            finally:
                await asyncio.to_thread(live.stop)

    asyncio.run(run())


def test_no_gripper_leaves_the_fingers_alone(script):
    async def run():
        async with Running(gripper=False) as r:
            live = follow(script, r.address)
            script.bpy.body["amount"] = 0.25
            try:
                await until(lambda: live.listener.connected)
                await asyncio.sleep(0.2)
                live.tick()
                assert script.bpy.body["amount"] == 0.25
                assert "no gripper" in live.status()[0]
            finally:
                await asyncio.to_thread(live.stop)

    asyncio.run(run())


def test_it_finds_the_bridge_again_after_a_restart(script):
    async def run():
        async with Running() as r:
            live = follow(script, r.address)
            try:
                await until(live.listener.hearing)
                await r.servers.stop()
                await until(lambda: not live.listener.connected)
                assert "Not hearing" in live.status()[0]
                await r.servers.start()
                await until(live.listener.hearing)
            finally:
                await asyncio.to_thread(live.stop)

    asyncio.run(run())


def test_lab_readings_can_be_matched(script):
    script.READS_OPEN, script.READS_CLOSED = 0.02, 0.9
    assert script.to_amount(0.02) == 0.0
    assert script.to_amount(0.0) == 0.0
    assert script.to_amount(0.46) == pytest.approx(0.5)
    assert script.to_amount(0.95) == 1.0
