"""OSC and HTTP/WebSocket servers.

Both bind to localhost. OSC comes in on `ports.osc_in` and goes out to
localhost on `ports.osc_out`. HTTP and WebSocket share `ports.http`, with the
WebSocket at `/ws` and a JSON snapshot at `/status`.

Any web page in the student's browser can try to open a WebSocket to
localhost, so WebSocket connections are only accepted from local pages, the
p5.js editor, files opened from disk, and origins listed in the config.
Programs that send no Origin header, such as TouchDesigner or Unity, are
accepted. The Host header is checked too, which blocks DNS rebinding.
"""

from __future__ import annotations

import asyncio
import errno
import logging
from urllib.parse import urlsplit

from aiohttp import WSMsgType, web
from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import AsyncIOOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

from .bridge import Bridge
from .config import Config
from .messages import MAX_JSON_BYTES, Message, MessageError, from_json, status_message, to_json

log = logging.getLogger(__name__)

STATE_HZ = 30
LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}
DEFAULT_ORIGINS = {
    "null",  # a page opened from a file
    "https://editor.p5js.org",
    "https://preview.p5js.org",
}


class PortInUse(OSError):
    pass


def origin_allowed(origin: str | None, extra: tuple[str, ...] = ()) -> bool:
    if origin is None:
        return True
    if origin in DEFAULT_ORIGINS or origin in extra:
        return True
    parts = urlsplit(origin)
    return parts.scheme in ("http", "https") and parts.hostname in LOCAL_HOSTS


def host_allowed(host: str | None) -> bool:
    if not host:
        return False
    hostname = urlsplit(f"//{host}").hostname
    return hostname in LOCAL_HOSTS


class Servers:
    def __init__(self, bridge: Bridge, config: Config) -> None:
        self._bridge = bridge
        self._cfg = config
        self._clients: set[web.WebSocketResponse] = set()
        self._runner: web.AppRunner | None = None
        self._osc_transport: asyncio.BaseTransport | None = None
        self._osc_out: SimpleUDPClient | None = None
        self._publisher: asyncio.Task | None = None

    async def start(self) -> None:
        bind = self._cfg.network.bind
        ports = self._cfg.ports

        app = web.Application(middlewares=[_check_host])
        app.router.add_get("/", self._index)
        app.router.add_get("/status", self._status)
        app.router.add_get("/ws", self._ws)
        self._runner = web.AppRunner(app, access_log=None)
        await self._runner.setup()
        try:
            await web.TCPSite(self._runner, bind, ports.http).start()
            dispatcher = Dispatcher()
            dispatcher.set_default_handler(self._on_osc)
            server = AsyncIOOSCUDPServer((bind, ports.osc_in), dispatcher, asyncio.get_running_loop())
            self._osc_transport, _ = await server.create_serve_endpoint()
        except OSError as e:
            await self.stop()
            if e.errno == errno.EADDRINUSE or getattr(e, "winerror", None) == 10048:
                raise PortInUse(
                    e.errno,
                    f"A port the bridge needs ({ports.http} or {ports.osc_in}) is already in use. "
                    "Another bridge may be running. Close it, or change [ports] in the config.",
                ) from None
            raise
        self._osc_out = SimpleUDPClient(bind, ports.osc_out)
        self._publisher = asyncio.create_task(self._publish())

    async def stop(self) -> None:
        if self._publisher is not None:
            self._publisher.cancel()
            try:
                await self._publisher
            except asyncio.CancelledError:
                pass
            self._publisher = None
        for ws in list(self._clients):
            await ws.close()
        if self._osc_transport is not None:
            self._osc_transport.close()
            self._osc_transport = None
        if self._runner is not None:
            await self._runner.cleanup()
            self._runner = None

    # OSC

    def _on_osc(self, address: str, *args) -> None:
        reply = self._bridge.handle(Message(address, tuple(args)))
        if reply is not None:
            self._send_osc(reply)

    def _send_osc(self, msg: Message) -> None:
        if self._osc_out is None:
            return
        try:
            self._osc_out.send_message(msg.address, list(msg.args))
        except OSError as e:
            log.debug("OSC send failed: %s", e)

    # HTTP and WebSocket

    async def _index(self, request: web.Request) -> web.Response:
        return web.Response(
            text="<!doctype html><title>ur-robot-bridge</title>"
            "<p>ur-robot-bridge is running. WebSocket at <code>/ws</code>, "
            'state at <a href="/status">/status</a>.</p>',
            content_type="text/html",
        )

    async def _status(self, request: web.Request) -> web.Response:
        return web.json_response(self._bridge.snapshot())

    async def _ws(self, request: web.Request) -> web.StreamResponse:
        origin = request.headers.get("Origin")
        if not origin_allowed(origin, self._cfg.network.allowed_origins):
            log.warning("Refused WebSocket from origin %s", origin)
            raise web.HTTPForbidden(text=f"Origin {origin} is not allowed. Add it to network.allowed_origins.")
        ws = web.WebSocketResponse(max_msg_size=MAX_JSON_BYTES * 4)
        await ws.prepare(request)
        self._clients.add(ws)
        try:
            async for frame in ws:
                if frame.type == WSMsgType.TEXT:
                    try:
                        reply = self._bridge.handle(from_json(frame.data))
                    except MessageError as e:
                        reply = status_message(f"Error: {e}")
                    if reply is not None:
                        await ws.send_str(to_json(reply))
                elif frame.type == WSMsgType.BINARY:
                    await ws.send_str(to_json(status_message("Error: send JSON text frames")))
        finally:
            self._clients.discard(ws)
        return ws

    # State out

    async def _publish(self) -> None:
        period = 1.0 / STATE_HZ
        while True:
            try:
                snap = self._bridge.snapshot()
                out = self._bridge.status_updates(snap)
                state = self._bridge.state_message(snap)
                if state is not None:
                    out.insert(0, state)
                for msg in out:
                    await self._broadcast(msg)
            except asyncio.CancelledError:
                raise
            except Exception:
                log.exception("State publishing failed")
            await asyncio.sleep(period)

    async def _broadcast(self, msg: Message) -> None:
        self._send_osc(msg)
        text = to_json(msg)
        for ws in list(self._clients):
            try:
                await ws.send_str(text)
            except (ConnectionResetError, RuntimeError):
                self._clients.discard(ws)


@web.middleware
async def _check_host(request: web.Request, handler):
    if not host_allowed(request.headers.get("Host")):
        raise web.HTTPForbidden(text="Host not allowed")
    return await handler(request)
