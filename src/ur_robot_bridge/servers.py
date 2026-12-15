"""OSC and HTTP/WebSocket servers.

Both bind to localhost. OSC comes in on `ports.osc_in` and goes out to
localhost on `ports.osc_out`. HTTP and WebSocket share `ports.http`, with the
WebSocket at `/ws`, a JSON snapshot at `/status`, and the status window at `/`.

The window's buttons use POST requests under `/api/`. Those are accepted only
from the bridge's own page, or from programs that send no Origin header such
as `ur-robot-bridge --stop`, and need the `X-Bridge-Control` header, which a
page on another site cannot add without the bridge's permission.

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
from importlib import resources
from pathlib import Path
from typing import Callable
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
CONTROL_HEADER = "X-Bridge-Control"
WEB_DIR = Path(str(resources.files("ur_robot_bridge") / "web"))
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


def control_allowed(origin: str | None, header: str | None, http_port: int) -> bool:
    """Whether a POST to /api/ may act. Only the bridge's own page, or a program."""
    if header != "1":
        return False
    if origin is None:
        return True
    parts = urlsplit(origin)
    return parts.scheme == "http" and parts.hostname in LOCAL_HOSTS and parts.port == http_port


class Servers:
    def __init__(self, bridge: Bridge, config: Config, on_exit: Callable[[], None] | None = None) -> None:
        """on_exit is called when /api/shutdown asks the bridge to quit."""
        self._bridge = bridge
        self._cfg = config
        self._on_exit = on_exit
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
        app.router.add_static("/ui/", WEB_DIR)
        app.router.add_get("/status", self._status)
        app.router.add_get("/ws", self._ws)
        app.router.add_post("/api/stop", self._api_stop)
        app.router.add_post("/api/resume", self._api_resume)
        app.router.add_post("/api/filter", self._api_filter)
        app.router.add_post("/api/shutdown", self._api_shutdown)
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

    async def _index(self, request: web.Request) -> web.FileResponse:
        return web.FileResponse(WEB_DIR / "index.html", headers={"Cache-Control": "no-store"})

    async def _status(self, request: web.Request) -> web.Response:
        snap = self._bridge.snapshot()
        p = self._cfg.ports
        snap["server"] = {
            "websocket_clients": len(self._clients),
            "http": p.http,
            "osc_in": p.osc_in,
            "osc_out": p.osc_out,
            "bind": self._cfg.network.bind,
        }
        return web.json_response(snap, headers={"Cache-Control": "no-store"})

    # Control, for the window and the command line

    def _check_control(self, request: web.Request) -> None:
        if not control_allowed(request.headers.get("Origin"), request.headers.get(CONTROL_HEADER), self._cfg.ports.http):
            log.warning("Refused control request from origin %s", request.headers.get("Origin"))
            raise web.HTTPForbidden(text="Control requests come only from the bridge's own window")

    async def _api_stop(self, request: web.Request) -> web.Response:
        self._check_control(request)
        self._bridge.stop("Stop button")
        return web.json_response({"ok": True, "status": "Stopped"})

    async def _api_resume(self, request: web.Request) -> web.Response:
        self._check_control(request)
        reply = self._bridge.resume()
        text = str(reply.args[0])
        return web.json_response({"ok": text == "Resumed", "status": text})

    async def _api_filter(self, request: web.Request) -> web.Response:
        self._check_control(request)
        try:
            body = await request.json()
            self._bridge.tune_filter(body["min_cutoff"], body["beta"])
        except (ValueError, KeyError, TypeError) as e:
            return web.json_response({"ok": False, "status": f"Filter not changed: {e}"}, status=400)
        return web.json_response({"ok": True, "status": "Filter changed"})

    async def _api_shutdown(self, request: web.Request) -> web.Response:
        self._check_control(request)
        self._bridge.stop("Bridge shutting down")
        log.info("Shutdown requested")
        if self._on_exit is not None:
            asyncio.get_running_loop().call_soon(self._on_exit)
        return web.json_response({"ok": True, "status": "Shutting down"})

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
