"""Opening and closing the room for phones, and the window's controls for it.

The room lives on the servers' event loop. The window's calls come from other
threads, so `call` hands them over and waits for the answer.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass
from typing import Any, Callable
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from .bridge import Bridge
from .config import LOOPBACK
from .messages import Message
from .room import Room, RoomError, check_kind, room_server

SHARE_KEYS = {"shareHost", "room", "app", "host", "shareRoom", "shareApp"}  # what p5-phone reads
CALL_TIMEOUT_S = 5.0


@dataclass(frozen=True)
class PhoneSettings:
    server: str
    page: str = ""  # the page the code opens
    open_at_start: bool = False  # for a run without a window, which has no button to press


def page_address(address: str) -> str:
    """A page's address without any room it was copied with."""
    address = address.strip()
    if not address:
        return ""
    parts = urlsplit(address)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise RoomError("The page's address must start with https://")
    query = [(k, v) for k, v in parse_qsl(parts.query, keep_blank_values=True) if k not in SHARE_KEYS]
    return urlunsplit((parts.scheme, parts.netloc, parts.path or "/", urlencode(query), ""))


class Phones:
    def __init__(self, bridge: Bridge, settings: PhoneSettings) -> None:
        check_kind(bridge)
        self._bridge = bridge
        self._server = room_server(settings.server)
        self._page = page_address(settings.page)
        self._loop: asyncio.AbstractEventLoop | None = None
        self.room: Room | None = None

    # On the event loop

    async def open(self) -> str:
        """Make a new room, and listen to phones. Never the last one's name, so an old link reaches nobody."""
        self._loop = asyncio.get_running_loop()
        if self.room is None:
            self.room = Room(self._bridge, self._server)
            self.room.start()
            self._bridge.listen_to("phones")
        return "Phones can join. Scan the code"

    async def close(self) -> str:
        room, self.room = self.room, None
        if room is not None:
            self._bridge.listen_to("laptop")
            await room.stop()
        return "Closed to phones"

    def publish(self, msg: Message) -> None:
        if self.room is not None:
            self.room.publish(msg)

    def info(self) -> dict[str, Any]:
        local = urlsplit(self._page).hostname in LOOPBACK
        info: dict[str, Any] = {"open": False, "server": self._server, "page": self._page, "page_local": local}
        room = self.room
        if room is not None:
            info.update(room.info(), open=True)
            if self._page:
                info["link"] = f"{self._page}{'&' if '?' in self._page else '?'}{room.join_query()}"
        return info

    # From the window's thread

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    def call(self, action: Callable[[], Any]) -> str:
        """Run action on the event loop and return its text."""

        async def run() -> str:
            out = action()
            return await out if asyncio.iscoroutine(out) else out

        if self._loop is None:
            return "Error: the bridge is still starting"
        return asyncio.run_coroutine_threadsafe(run(), self._loop).result(CALL_TIMEOUT_S)

    def with_room(self, action: Callable[[Room], str]) -> str:
        return self.call(lambda: action(self.room) if self.room is not None else "Error: phones are not let in")

    def set_page(self, address: str) -> str:
        try:
            self._page = page_address(address)
        except RoomError as e:
            return f"Error: {e}"
        return "The code opens your page" if self._page else "No page set"
