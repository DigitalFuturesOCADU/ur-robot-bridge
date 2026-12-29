"""Calls only the bridge's own window can make.

pywebview passes these from the window's page to Python directly, without
HTTP. No other program, browser tab or sketch can reach them, so a stop made
at the window or by the robot is cleared only by a person at the window, and
only a person at the window can make the working area larger again, let phones
in, or give someone a turn.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from . import units

if TYPE_CHECKING:
    from .bridge import Bridge
    from .phones import Phones


class WindowApi:
    """Exposed to the window's page as window.pywebview.api."""

    def __init__(self, bridge: Bridge, phones: Phones | None = None) -> None:
        self._bridge = bridge  # private, so pywebview does not expose it
        self._phones = phones

    def resume(self) -> dict[str, Any]:
        text = str(self._bridge.resume().args[0])
        return {"ok": text == "Resumed", "status": text}

    def set_working_area(self, corners: list) -> dict[str, Any]:
        """Two corners, x y z and x y z, in cm. The window may widen it back to the full box, senders may not."""
        if (
            not isinstance(corners, list)
            or len(corners) != 6
            or any(isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v) for v in corners)
        ):
            return {"ok": False, "status": "The working area needs six numbers in cm"}
        metres = [units.m(v) for v in corners]
        ok, text = self._bridge.set_working_area(tuple(metres[:3]), tuple(metres[3:]), by_window=True)
        return {"ok": ok, "status": text}

    def full_working_area(self) -> dict[str, Any]:
        ok, text = self._bridge.reset_working_area(by_window=True)
        return {"ok": ok, "status": text}

    # Phones

    def phones_open(self) -> dict[str, Any]:
        return self._phone_call(lambda p: p.call(p.open))

    def phones_close(self) -> dict[str, Any]:
        return self._phone_call(lambda p: p.call(p.close))

    def phones_page(self, address: str) -> dict[str, Any]:
        return self._phone_call(lambda p: p.set_page(str(address)))

    def phones_give(self, member: str) -> dict[str, Any]:
        return self._phone_call(lambda p: p.with_room(lambda room: room.give(str(member))))

    def phones_take_back(self) -> dict[str, Any]:
        return self._phone_call(lambda p: p.with_room(lambda room: room.take_back()))

    def phones_first_touch(self, on: bool) -> dict[str, Any]:
        return self._phone_call(lambda p: p.with_room(lambda room: room.set_first_touch(on is True)))

    def listen_to(self, who: str) -> dict[str, Any]:
        """The laptop or the phones. Phones only while they are let in."""
        if who == "phones" and (self._phones is None or self._phones.room is None):
            return {"ok": False, "status": "Let phones in first"}
        try:
            return {"ok": True, "status": self._bridge.listen_to(who)}
        except ValueError as e:
            return {"ok": False, "status": f"Error: {e}"}

    def _phone_call(self, action) -> dict[str, Any]:
        if self._phones is None:
            return {"ok": False, "status": "Error: this bridge was started without phones"}
        try:
            text = action(self._phones)
        except Exception as e:  # shown at the window, not lost in pywebview
            return {"ok": False, "status": f"Error: {e or type(e).__name__}"}
        return {"ok": not text.startswith("Error"), "status": text}
