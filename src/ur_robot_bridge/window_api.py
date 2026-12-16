"""Calls only the bridge's own window can make.

pywebview passes these from the window's page to Python directly, without
HTTP. No other program, browser tab or sketch can reach them, so a stop made
at the window or by the robot is cleared only by a person at the window, and
only a person at the window can make the working area larger again.
"""

from __future__ import annotations

import math
from typing import TYPE_CHECKING, Any

from . import units

if TYPE_CHECKING:
    from .bridge import Bridge


class WindowApi:
    """Exposed to the window's page as window.pywebview.api."""

    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge  # private, so pywebview does not expose it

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
