"""OSC and WebSocket servers on loopback ports, against the fake driver."""

import asyncio
import json
import socket

import aiohttp
import pytest
from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import AsyncIOOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

from ur_robot_bridge.bridge import Bridge
from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.servers import PortInUse, Servers, host_allowed, origin_allowed

from .conftest import make_config


def free_port(kind=socket.SOCK_STREAM):
    with socket.socket(socket.AF_INET, kind) as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def make_config_with_free_ports(**extra):
    return make_config(
        ports={
            "osc_in": free_port(socket.SOCK_DGRAM),
            "osc_out": free_port(socket.SOCK_DGRAM),
            "http": free_port(),
        },
        **extra,
    )


class Running:
    """A bridge with its servo loop and servers, for one test."""

    def __init__(self, **extra):
        self.config = make_config_with_free_ports(**extra)
        self.driver = FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))
        self.bridge = Bridge(self.config, self.driver)
        self.servers = Servers(self.bridge, self.config)

    async def __aenter__(self):
        self.bridge.start()
        await self.servers.start()
        return self

    async def __aexit__(self, *exc):
        self.bridge.stop("test over")
        await self.servers.stop()
        self.bridge.shutdown()

    @property
    def ws_url(self):
        return f"http://127.0.0.1:{self.config.ports.http}/ws"


async def send_targets(ws, target, seconds, rate=60):
    for _ in range(int(seconds * rate)):
        await ws.send_str(json.dumps({"address": "/target", "args": list(target)}))
        await asyncio.sleep(1 / rate)


def test_origin_rules():
    assert origin_allowed(None)
    assert origin_allowed("null")
    assert origin_allowed("http://localhost:5173")
    assert origin_allowed("http://127.0.0.1:8000")
    assert origin_allowed("https://preview.p5js.org")
    assert not origin_allowed("https://evil.example")
    assert not origin_allowed("http://localhost.evil.example")
    assert origin_allowed("https://me.github.io", ("https://me.github.io",))


def test_host_rules():
    assert host_allowed("localhost:8765")
    assert host_allowed("127.0.0.1:8765")
    assert host_allowed("[::1]:8765")
    assert not host_allowed("evil.example:8765")
    assert not host_allowed(None)


def test_websocket_target_moves_the_arm_and_state_comes_back():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as session:
            async with session.ws_connect(r.ws_url) as ws:
                sender = asyncio.create_task(send_targets(ws, (4.0, -65.0, 40.0), 1.5))
                got_state = None
                while not sender.done():
                    msg = json.loads((await ws.receive(timeout=2)).data)
                    if msg["address"] == "/state":
                        got_state = msg["args"]
                await sender
            assert got_state is not None
            assert got_state[0] == pytest.approx(4.0, abs=0.5)  # cm
            assert got_state[3] == "follow"
            assert len(r.driver.setpoints) > 0

    asyncio.run(go())


def test_websocket_bad_message_gets_an_error():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as session:
            async with session.ws_connect(r.ws_url) as ws:
                await ws.send_str("hello")
                for _ in range(100):
                    msg = json.loads((await ws.receive(timeout=2)).data)
                    if msg["address"] == "/status" and msg["args"][0].startswith("Error"):
                        break
                else:
                    pytest.fail("no error reply")
            assert r.driver.setpoints == []

    asyncio.run(go())


def test_websocket_stop_latches():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as session:
            async with session.ws_connect(r.ws_url) as ws:
                await send_targets(ws, (0.0, -65.0, 40.0), 0.3)
                await ws.send_str(json.dumps({"address": "/stop"}))
                await asyncio.sleep(0.1)
                assert r.bridge.gate.latched
                n = len(r.driver.setpoints)
                await send_targets(ws, (0.0, -65.0, 40.0), 0.3)
                assert len(r.driver.setpoints) == n

    asyncio.run(go())


def test_websocket_from_unknown_web_page_is_refused():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as session:
            with pytest.raises(aiohttp.WSServerHandshakeError) as e:
                await session.ws_connect(r.ws_url, origin="https://evil.example")
            assert e.value.status == 403

    asyncio.run(go())


def test_websocket_from_configured_origin_is_allowed():
    async def go():
        extra = {"network": {"allowed_origins": ["https://me.github.io"]}}
        async with Running(**extra) as r, aiohttp.ClientSession() as session:
            async with session.ws_connect(r.ws_url, origin="https://me.github.io"):
                pass

    asyncio.run(go())


def test_wrong_host_header_is_refused():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as session:
            url = f"http://127.0.0.1:{r.config.ports.http}/status"
            async with session.get(url, headers={"Host": "evil.example"}) as resp:
                assert resp.status == 403
            async with session.get(url) as resp:
                assert resp.status == 200
                assert (await resp.json())["robot"]["name"] == "arm-a"

    asyncio.run(go())


def test_osc_target_moves_the_arm_and_state_comes_back():
    async def go():
        async with Running() as r:
            received = []
            d = Dispatcher()
            d.map("/state", lambda addr, *args: received.append(args))
            listener = AsyncIOOSCUDPServer(("127.0.0.1", r.config.ports.osc_out), d, asyncio.get_running_loop())
            transport, _ = await listener.create_serve_endpoint()
            try:
                client = SimpleUDPClient("127.0.0.1", r.config.ports.osc_in)
                for _ in range(90):
                    client.send_message("/target", [-4.0, -65.0, 40.0])
                    await asyncio.sleep(1 / 60)
            finally:
                transport.close()
            assert len(r.driver.setpoints) > 0
            assert received
            assert received[-1][0] == pytest.approx(-4.0, abs=0.5)  # cm

    asyncio.run(go())


def test_port_in_use_is_reported_clearly():
    async def go():
        async with Running() as r:
            second = Servers(Bridge(r.config, FakeDriver()), r.config)
            with pytest.raises(PortInUse) as e:
                await second.start()
            assert "Another bridge" in e.value.strerror

    asyncio.run(go())
