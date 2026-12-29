"""A room that phones join to drive the fake robot or URSim. See docs/PHONES_PLAN.md.

The bridge joins the room as one more member, over an outgoing WebSocket, so
it opens no port. The server is P5PhoneShare, from the p5-phone repository.
Each run makes a new room, named after a secret key that only this bridge has.
A server that knows room owners shows every phone which member holds the key,
so no page can pose as the robot. It also chooses every member's id. An older
server does neither. A room never opens for a real arm, see check_kind.

One member drives at a time, see seat.py. Anyone in the room can stop. Phone
messages go through Bridge.handle, as every sender's do, so the same limits and
watchdog apply.
"""

from __future__ import annotations

import asyncio
import collections
import hashlib
import json
import logging
import secrets
import time
from typing import Any, Callable
from urllib.parse import quote, urlencode, urlsplit

import aiohttp
from yarl import URL

from .bridge import Bridge
from .messages import MAX_JSON_BYTES, Message, MessageError, from_json, status_message, workspace_message
from .seat import Seat

log = logging.getLogger(__name__)

APP = "robot"
PROTOCOL = 2  # P5PhoneShare's PROTOCOL.md
STATE_S = 0.2  # /state to the room. A driving phone's screen needs no more
REPLY_S = 1.0  # the same reply goes out at most this often
LATE_S = 0.2  # a target this much later than the phone's quickest is dropped
LATE_WINDOW_S = 30.0  # how far back the quickest is looked for
HEARTBEAT_S = 4.0  # how often the connection is checked
RETRY_S = (1.0, 2.0, 5.0)

STOP = "/stop"
ASK = "/drive/ask"  # ask the window for the seat
GIVE = "/drive/give"  # give the seat up
STREAMED = frozenset({"/target", "/look"})
DRIVES = frozenset({
    "/target", "/move", "/look", "/pose", "/clip/play", "/clip/stop",
    "/gripper", "/gripper/open", "/gripper/close",
})  # fmt: skip

NOT_ARMS = "Phones work with the fake robot and URSim for now, not with an arm"

WORDS = (
    "amber", "birch", "canyon", "cedar", "comet", "coral", "delta", "ember", "fern", "flint",
    "garnet", "hazel", "iris", "jade", "kayak", "lagoon", "maple", "meadow", "opal", "orbit",
    "pebble", "quartz", "reef", "slate", "spruce", "tundra", "willow", "zinc",
)  # fmt: skip
TAG_LETTERS = "abcdefghijkmnpqrstuvwxyz23456789"  # 32, as in P5PhoneShare
TAG_LENGTH = 16


class RoomError(Exception):
    """The room cannot be opened. The message says why."""


def room_server(address: str) -> str:
    """The server's address, checked. It must be https, or a server on this computer."""
    parts = urlsplit(address.strip())
    local = parts.hostname in ("localhost", "127.0.0.1")
    if not parts.hostname or parts.scheme not in ("https", "http") or (parts.scheme == "http" and not local):
        raise RoomError("The phone server's address must start with https://")
    return f"{parts.scheme}://{parts.netloc}"


def owner_tag(key: str) -> str:
    """The end of the room's name for a key. The name can be public, and does not
    give the key away. P5PhoneShare's PROTOCOL.md has the recipe."""
    digest = hashlib.sha256(f"p5-phone-share owner:{key}".encode()).digest()
    number = int.from_bytes(digest, "big")
    return "".join(TAG_LETTERS[number >> (256 - 5 * (i + 1)) & 31] for i in range(TAG_LENGTH))


def new_room() -> tuple[str, str]:
    """A new room's name, and the key that proves it is this bridge's."""
    key = secrets.token_urlsafe(32)
    return f"{secrets.choice(WORDS)}.{owner_tag(key)}", key


def short_name(room: str) -> str:
    """What people compare between a phone and the window."""
    word, _, tag = room.partition(".")
    return f"{word}-{tag[:4]}"


def check_kind(bridge: Bridge) -> None:
    """Phones may drive the fake robot, or URSim on this computer. The maintainer decides about arms."""
    if bridge.robot_kind not in ("fake", "sim"):
        raise RoomError(NOT_ARMS)


class Arrivals:
    """Tells late messages from one phone.

    The phone's clock and this one differ by an unknown amount, so a message is
    compared with that phone's quickest recent one, not with the time here.
    After a network hiccup the held-up targets arrive together. Those are old
    news, and following them would replay a movement the finger already made.
    """

    def __init__(self) -> None:
        self._trips: collections.deque[tuple[float, float]] = collections.deque()  # rising trips, by arrival
        self._last_sent = float("-inf")

    def late(self, sent: float, now: float) -> float:
        """How much later than usual, in seconds, this message is."""
        if sent < self._last_sent - 1.0:  # the phone's clock was set back
            self._trips.clear()
        self._last_sent = sent
        trip = now - sent
        while self._trips and self._trips[-1][1] >= trip:
            self._trips.pop()
        self._trips.append((now, trip))
        while now - self._trips[0][0] > LATE_WINDOW_S:
            self._trips.popleft()
        return trip - self._trips[0][1]


class Room:
    def __init__(self, bridge: Bridge, server: str, *, clock: Callable[[], float] = time.monotonic) -> None:
        check_kind(bridge)
        self._bridge = bridge
        self._server = room_server(server)
        self._clock = clock
        self.name, self._key = new_room()  # the key goes to the server only, never into info or a log
        self.proved = False  # the server confirmed this bridge as the room's owner
        self._id = ""  # this bridge's own id in the room
        self._direct = False  # the server can send an event to one member
        self.seat = Seat(lambda: self._clock())
        self.late = 0  # targets dropped for arriving late
        self._phones: dict[str, str] = {}  # id: the name to show
        self._arrivals: dict[str, Arrivals] = {}
        self._told: dict[str, Any] = {}  # what the room knows about the seat
        self._ws: aiohttp.ClientWebSocketResponse | None = None
        self._out: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=100)
        self._task: asyncio.Task | None = None
        self._closing = False
        self._state_sent = 0.0
        self._replied: tuple[str, float] = ("", 0.0)

    @property
    def connected(self) -> bool:
        return self._ws is not None

    def start(self) -> None:
        self._task = asyncio.create_task(self._run())
        log.info("Room for phones: %s. Add this to your page's address: ?%s", self.name, self.join_query())

    async def stop(self) -> None:
        if self._task is None:
            return
        self._closing = True
        self._task.cancel()
        try:
            await self._task
        except asyncio.CancelledError:
            pass
        self._task = None

    def join_query(self) -> str:
        """What a page's address needs to join, as p5-phone's Share reads it."""
        return urlencode({"shareHost": self._server, "room": self.name, "app": APP}, safe=":/")

    def info(self) -> dict[str, Any]:
        return {
            "room": self.name,
            "short": short_name(self.name),
            "proved": self.proved,
            "server": self._server,
            "join": self.join_query(),
            "connected": self.connected,
            "members": [
                {"id": i, "name": n, "driving": i == self.seat.driver, "asking": i in self.seat.asking}
                for i, n in list(self._phones.items())
            ],
            "first_touch": self.seat.first_touch,
            "late": self.late,
        }

    def publish(self, msg: Message) -> None:
        """Pass one of the bridge's outgoing messages to the room."""
        if not self.connected or not self._phones:
            return
        if msg.address == "/state":
            now = self._clock()
            if now - self._state_sent < STATE_S:
                return
            self._state_sent = now
        elif msg.address != "/status":
            return
        self._emit(msg)

    # Connection

    def _url(self) -> URL:
        # p5-phone encodes the whole key. The server compares it as sent, so this must match.
        key = quote(f"{APP}:{self.name}", safe="")
        return URL(f"{self._server}/parties/share-room/{key}", encoded=True)

    async def _run(self) -> None:
        tries = 0
        async with aiohttp.ClientSession() as session:
            while True:
                try:
                    async with session.ws_connect(
                        self._url(), heartbeat=HEARTBEAT_S, timeout=aiohttp.ClientWSTimeout(ws_close=2.0),
                        max_msg_size=1 << 20,
                    ) as ws:  # fmt: skip
                        await self._stay(ws)
                    tries = 0
                    log.warning("The room for phones closed")
                except RoomError as e:
                    log.error("%s", e)
                except (aiohttp.ClientError, asyncio.TimeoutError, OSError) as e:
                    log.warning("Cannot reach the room for phones: %s", e)
                await asyncio.sleep(RETRY_S[min(tries, len(RETRY_S) - 1)])
                tries += 1

    async def _stay(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while not self._out.empty():  # nothing from before a reconnect
            self._out.get_nowait()
        name = self._bridge.config.robot.name
        self._told = self._seat_news()
        await ws.send_json({
            "type": "hello", "v": PROTOCOL, "app": APP, "room": self.name, "shared": {}, "quiet": True,
            "owner": self._key,
            "me": {"role": "robot", "name": name, "short": short_name(self.name), "kind": self._bridge.robot_kind, **self._told},
        })  # fmt: skip
        sender = asyncio.create_task(self._send(ws))
        try:
            async for frame in ws:
                if frame.type == aiohttp.WSMsgType.TEXT:
                    self._on_frame(ws, frame.data)
        finally:
            sender.cancel()
            self._ws = None
            self.proved = False
            self._keep_only({}, "Closed to phones" if self._closing else "The connection to the phones was lost")

    async def _send(self, ws: aiohttp.ClientWebSocketResponse) -> None:
        while True:
            msg = await self._out.get()
            try:
                await ws.send_json(msg)
            except (ConnectionResetError, RuntimeError):
                return  # the receiving side ends the connection

    def _queue(self, msg: dict[str, Any]) -> None:
        try:
            self._out.put_nowait({"v": PROTOCOL, **msg})
        except asyncio.QueueFull:
            pass  # a stuck connection. State goes stale, and the heartbeat ends it

    def _emit(self, msg: Message, to: str | None = None) -> None:
        """Tell the room, or one phone. An older server can only tell everyone."""
        out = {"type": "emit", "name": msg.address, "data": list(msg.args)}
        if to is not None and self._direct:
            out["to"] = to
        self._queue(out)

    # From the room

    def _on_frame(self, ws: aiohttp.ClientWebSocketResponse, text: str) -> None:
        try:
            msg = json.loads(text)
        except ValueError:
            return
        if not isinstance(msg, dict):
            return
        kind = msg.get("type")
        if kind == "welcome":
            self._id = str(msg.get("clientId") or "")
            self._direct = msg.get("direct") is True
            self.proved = bool(self._id) and msg.get("owner") == self._id
            if "owner" in msg and not self.proved:
                raise RoomError("The phone server did not accept this room as the bridge's own. Phones stay out")
            if not self.proved:
                log.warning("This phone server cannot show which member is the robot. Use it for trials only")
            self._ws = ws
            self._members(msg.get("guests"))
            self._send_area()
            log.info("The room for phones is open: %s", self.name)
        elif kind == "presence":
            self._members(msg.get("guests"))
            if msg.get("joined"):
                self._send_area(str(msg["joined"]))
        elif kind == "emit":
            self._on_event(msg)
        elif kind == "error":
            log.warning("The phone server says: %s", msg.get("message"))

    def _members(self, guests: Any) -> None:
        phones: dict[str, str] = {}
        for g in guests if isinstance(guests, list) else []:
            if isinstance(g, dict) and isinstance(g.get("id"), str):
                data = g.get("data") if isinstance(g.get("data"), dict) else {}
                # On an older server this bridge's lost connection can still be listed. On a newer
                # one, anyone else who says it is a robot is listed like the rest.
                if g["id"] != self._id and (self.proved or data.get("role") != "robot"):
                    phones[g["id"]] = self._phones.get(g["id"]) or self._name(data.get("name"), phones)
        self._keep_only(phones, "The driver left")

    def _name(self, wanted: Any, others: dict[str, str]) -> str:
        """The name a phone gave, with a number if someone has it already."""
        name = str(wanted or "Phone").strip()[:30] or "Phone"
        taken = {*others.values(), *self._phones.values()}
        return next(n for n in (name, *(f"{name} {i}" for i in range(2, 1000))) if n not in taken)

    def _keep_only(self, phones: dict[str, str], why: str) -> None:
        before = self.seat.driver
        for gone in self._phones.keys() - phones.keys():
            self.seat.leave(gone)
            self._arrivals.pop(gone, None)
        self._phones = phones
        self._seat_changed(before, why)

    def _on_event(self, msg: dict[str, Any]) -> None:
        address, sender, data = msg.get("name"), msg.get("clientId"), msg.get("data", [])
        if not isinstance(address, str) or sender not in self._phones:
            return
        args, sent = (data.get("args", []), data.get("t")) if isinstance(data, dict) else (data, None)
        if address == STOP:  # anyone in the room, and cleared only in the window
            self._bridge.stop("Stopped from a phone")
            self._emit(status_message("Stopped from a phone. Resume in the bridge's window."))
            return
        before = self.seat.driver
        if address in (ASK, GIVE):
            self.seat.ask(sender) if address == ASK else self.seat.leave(sender)
            self._seat_changed(before, "The driver gave up the turn")
            return
        if address not in DRIVES:
            self._reply(status_message(f"Error: phones cannot send {address[:40]}"), sender)
            return
        if address in STREAMED:
            if isinstance(sent, bool) or not isinstance(sent, (int, float)):
                self._reply(status_message(f'Error: {address} from a phone needs {{"args": [...], "t": Date.now()}}'), sender)
                return
            if self._arrivals.setdefault(sender, Arrivals()).late(sent / 1000, self._clock()) > LATE_S:
                self.late += 1  # not fed to the watchdog either, so the arm pauses if they are all late
                return
        if not self.seat.may_drive(sender):
            return  # the page shows who is driving
        self._seat_changed(before, "Someone else is driving")
        try:
            text = json.dumps({"address": address, "args": args})
            reply = self._bridge.handle(from_json(text[: MAX_JSON_BYTES + 1]), source="phone")
        except MessageError as e:
            reply = status_message(f"Error: {e}")
        if reply is not None:
            self._reply(reply, sender)

    # The seat. The window's controls run on the servers' event loop, see phones.py.

    def give(self, member: str) -> str:
        if member not in self._phones:
            return "Error: that phone is not in the room"
        before = self.seat.driver
        self.seat.give(member)
        self._seat_changed(before, "Someone else is driving")
        return f"{self._phones[member]} is driving"

    def take_back(self) -> str:
        before = self.seat.driver
        self.seat.take_back()
        self._seat_changed(before, "The turn was taken back")
        return "Nobody is driving. Give someone a turn"

    def set_first_touch(self, on: bool) -> str:
        self.seat.first_touch = on
        self._seat_changed(self.seat.driver, "")
        return "The first to touch drives" if on else "Only this window gives turns"

    def _seat_news(self) -> dict[str, Any]:
        return {"driver": self.seat.driver, "firstTouch": self.seat.first_touch, "asking": list(self.seat.asking)}

    def _seat_changed(self, before: str | None, why: str) -> None:
        """Stop what the last driver started, and tell the room."""
        if before is not None and self.seat.driver != before:
            self._bridge.halt(why)
        news = self._seat_news()
        ops = [{"scope": "me", "path": k, "value": v} for k, v in news.items() if self._told.get(k) != v]
        self._told = news
        if ops and self.connected:
            self._queue({"type": "batch", "ops": ops})

    def _send_area(self, to: str | None = None) -> None:
        area = self._bridge.gate.workspace
        self._emit(workspace_message(area.min, area.max), to)

    def _reply(self, reply: Message, to: str) -> None:
        """Answer one phone. A stream of bad messages gets one answer a second, not one each."""
        now, text = self._clock(), f"{to} {reply.args}"
        if text == self._replied[0] and now - self._replied[1] < REPLY_S:
            return
        self._replied = (text, now)
        self._emit(reply, to)
