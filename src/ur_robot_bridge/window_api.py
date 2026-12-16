"""Calls only the bridge's own window can make.

pywebview passes these from the window's page to Python directly, without
HTTP. No other program, browser tab or sketch can reach them, so a stop made
at the window or by the robot is cleared only by a person at the window.
"""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from .bridge import Bridge


class WindowApi:
    """Exposed to the window's page as window.pywebview.api."""

    def __init__(self, bridge: Bridge) -> None:
        self._bridge = bridge  # private, so pywebview does not expose it

    def resume(self) -> dict[str, Any]:
        text = str(self._bridge.resume().args[0])
        return {"ok": text == "Resumed", "status": text}
