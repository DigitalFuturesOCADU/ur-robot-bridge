"""Units for people, and the conversions to the units the code uses.

Messages, the window and the config file use centimetres and degrees, in the
robot base frame. The code uses metres and radians, matching ur_rtde. The
boundaries (message parsing, config loading, status text) convert with these
helpers, and nothing else in the code sees centimetres or degrees.
"""

from __future__ import annotations

import math
from typing import Iterable

CM = 0.01  # metres in a centimetre
DEG = math.pi / 180.0  # radians in a degree


def m(cm: float) -> float:
    return cm / 100.0  # dividing keeps 19.4 cm as 0.194 m exactly


def cm(metres: float) -> float:
    return metres * 100.0


def rad(degrees: float) -> float:
    return degrees * DEG


def deg(radians: float) -> float:
    return radians / DEG


def cm_text(metres: float | Iterable[float], places: int = 1) -> str:
    """A distance or a point as text for people: "4.5 cm" or "[40.0, -75.0, 55.0] cm"."""
    if isinstance(metres, (int, float)):
        return f"{cm(metres):.{places}f} cm"
    return "[" + ", ".join(f"{cm(v):.{places}f}" for v in metres) + "] cm"


def deg_text(radians: float, places: int = 0) -> str:
    return f"{deg(radians):.{places}f}°"
