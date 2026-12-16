"""Parse, validate, and encode bridge messages.

OSC and WebSocket carry the same messages. WebSocket frames are JSON objects
with an `address` and an `args` array, for example
`{"address": "/target", "args": [0.5, 0.5, 0.2]}`.

Positions arrive in centimetres in the robot base frame, and angles in
degrees. `parse_command` turns them into metres and radians, and the outgoing
messages turn them back. Nothing past this module sees centimetres or degrees.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Union

from . import units

MAX_JSON_BYTES = 4096
MAX_NAME_LENGTH = 64


class MessageError(ValueError):
    """A message that cannot be used. The text is sent back to the sender."""


@dataclass(frozen=True)
class Message:
    address: str
    args: tuple[Any, ...] = ()


# Incoming commands


@dataclass(frozen=True)
class Target:
    point: tuple[float, float, float]  # metres, base frame
    # (yaw, tilt_x, tilt_y) in radians from the config orientation, or None for the config orientation.
    angles: tuple[float, float, float] | None = None


@dataclass(frozen=True)
class Look:
    """Reach toward a point and point the look axis at it, like a desk lamp. Streamed like Target."""

    point: tuple[float, float, float]  # metres, base frame; may be outside the box
    distance: float  # metres, from the gripper tip
    roll: float = 0.0  # radians, about the look axis


@dataclass(frozen=True)
class LookAxis:
    """Set which tool axis looks, and how far a held object reaches along it."""

    axis: str  # one of +x -x +y -y +z -z
    length: float | None = None  # metres; None keeps the current length


@dataclass(frozen=True)
class WorkspaceSet:
    """Make the working area smaller than the config's box, from two corners."""

    corner_a: tuple[float, float, float]  # metres, base frame
    corner_b: tuple[float, float, float]


@dataclass(frozen=True)
class WorkspaceReset:
    """Make the working area as large as it may be again."""


@dataclass(frozen=True)
class WorkspaceQuery:
    """Ask for the workspace box. The bridge answers with /workspace."""


@dataclass(frozen=True)
class Move:
    """Go to one point and stop there, like a MoveL on the pendant."""

    point: tuple[float, float, float]  # metres, base frame
    angles: tuple[float, float, float] | None = None  # as for Target
    speed: float | None = None  # 0 to 1 of max_speed; None for the approach speed


@dataclass(frozen=True)
class Pose:
    name: str
    speed: float | None = None  # 0 to 1 of max_speed; None for the approach speed


@dataclass(frozen=True)
class ClipPlay:
    name: str
    speed: float


@dataclass(frozen=True)
class ClipStop:
    pass


@dataclass(frozen=True)
class Stop:
    pass


@dataclass(frozen=True)
class Resume:
    pass


@dataclass(frozen=True)
class Gripper:
    """Close the gripper to an amount, 0 open and 1 closed. Speed and force are
    0 to 1 of the configured caps."""

    closed: float
    speed: float = 1.0
    force: float = 1.0


Command = Union[Target, Move, Look, LookAxis, WorkspaceQuery, WorkspaceSet, WorkspaceReset, Pose, ClipPlay, ClipStop, Stop, Resume, Gripper]


def parse_command(msg: Message) -> Command:
    a = msg.args
    match msg.address:
        case "/target":
            if len(a) not in (3, 4, 6):
                raise MessageError(
                    "/target needs x y z in centimetres, then optionally yaw, or yaw tilt_x tilt_y, in degrees"
                )
            values = [_number(v, "/target") for v in a]
            angles = None
            if len(values) > 3:
                degrees = values[3:] + [0.0] * (6 - len(values))
                angles = tuple(units.rad(d) for d in degrees)
            return Target(tuple(units.m(v) for v in values[:3]), angles)  # type: ignore[arg-type]
        case "/move":
            # x y z, then yaw, or yaw tilt_x tilt_y, then speed. The count says which.
            shapes = {3: (0, False), 4: (1, False), 5: (1, True), 6: (3, False), 7: (3, True)}
            if len(a) not in shapes:
                raise MessageError(
                    "/move needs x y z in centimetres, then optionally yaw, or yaw tilt_x tilt_y, "
                    "in degrees, then optionally a speed from 0 to 1"
                )
            values = [_number(v, "/move") for v in a]
            n_angles, has_speed = shapes[len(a)]
            angles = None
            if n_angles:
                degrees = values[3 : 3 + n_angles] + [0.0] * (3 - n_angles)
                angles = tuple(units.rad(d) for d in degrees)
            speed = _speed(values[-1], "/move") if has_speed else None
            return Move(tuple(units.m(v) for v in values[:3]), angles, speed)  # type: ignore[arg-type]
        case "/look":
            if len(a) not in (4, 5):
                raise MessageError(
                    "/look needs the look point x y z and a distance from it, in centimetres, "
                    "then optionally a roll in degrees"
                )
            values = [_number(v, "/look") for v in a]
            if values[3] < 0:
                raise MessageError("/look distance must be 0 or more")
            roll = units.rad(values[4]) if len(values) == 5 else 0.0
            return Look(tuple(units.m(v) for v in values[:3]), units.m(values[3]), roll)  # type: ignore[arg-type]
        case "/workspace/set":
            if len(a) != 6:
                raise MessageError("/workspace/set needs two corners, x y z and x y z, in centimetres")
            values = [units.m(_number(v, "/workspace/set")) for v in a]
            return WorkspaceSet(tuple(values[:3]), tuple(values[3:]))  # type: ignore[arg-type]
        case "/workspace/reset":
            if a:
                raise MessageError("/workspace/reset takes no arguments")
            return WorkspaceReset()
        case "/look/axis":
            if len(a) not in (1, 2):
                raise MessageError("/look/axis needs an axis (+x -x +y -y +z -z), then optionally the object length in cm")
            if not isinstance(a[0], str):
                raise MessageError("/look/axis axis must be text, one of +x -x +y -y +z -z")
            axis = a[0].strip().lower()
            axis = axis if axis[:1] in "+-" else f"+{axis}"
            if axis not in ("+x", "-x", "+y", "-y", "+z", "-z"):
                raise MessageError("/look/axis axis must be one of +x -x +y -y +z -z")
            length = None
            if len(a) == 2:
                length = _number(a[1], "/look/axis")
                if length < 0:
                    raise MessageError("/look/axis object length must be 0 or more")
                length = units.m(length)
            return LookAxis(axis, length)
        case "/pose":
            if len(a) not in (1, 2):
                raise MessageError("/pose needs the pose name, then optionally a speed from 0 to 1")
            return Pose(_name(a[0], "/pose"), _speed(_number(a[1], "/pose"), "/pose") if len(a) == 2 else None)
        case "/clip/play":
            if len(a) not in (1, 2):
                raise MessageError("/clip/play needs a clip name and an optional speed from 0 to 1")
            speed = _number(a[1], "/clip/play") if len(a) == 2 else 1.0
            if not 0.0 < speed <= 1.0:
                raise MessageError("/clip/play speed must be above 0 and at most 1")
            return ClipPlay(_name(a[0], "/clip/play"), speed)
        case "/clip/stop":
            _no_args(msg)
            return ClipStop()
        case "/gripper":
            if not 1 <= len(a) <= 3:
                raise MessageError("/gripper needs an amount, 0 open to 1 closed, then optionally speed and force, each 0 to 1")
            return Gripper(*(_number(v, "/gripper") for v in a))
        case "/gripper/open" | "/gripper/close":
            if len(a) > 2:
                raise MessageError(f"{msg.address} takes optional speed and force, each 0 to 1")
            closed = 1.0 if msg.address == "/gripper/close" else 0.0
            return Gripper(closed, *(_number(v, msg.address) for v in a))
        case "/workspace":
            _no_args(msg)
            return WorkspaceQuery()
        case "/stop":
            _no_args(msg)
            return Stop()
        case "/resume":
            _no_args(msg)
            return Resume()
    raise MessageError(f"Unknown address {msg.address}")


# WebSocket JSON


def from_json(text: str | bytes) -> Message:
    if len(text) > MAX_JSON_BYTES:
        raise MessageError(f"Message is longer than {MAX_JSON_BYTES} bytes")
    try:
        data = json.loads(text)
    except (json.JSONDecodeError, UnicodeDecodeError):
        raise MessageError("Message is not valid JSON") from None
    if not isinstance(data, dict):
        raise MessageError('Message must be a JSON object with "address" and "args"')
    address = data.get("address")
    args = data.get("args", [])
    if not isinstance(address, str) or not address.startswith("/"):
        raise MessageError('Message needs an "address" starting with /')
    if not isinstance(args, list):
        raise MessageError('"args" must be an array')
    return Message(address, tuple(args))


def to_json(msg: Message) -> str:
    return json.dumps({"address": msg.address, "args": list(msg.args)}, separators=(",", ":"))


# Outgoing messages


def state_message(
    position: tuple[float, float, float], mode: str, busy: bool, angles: tuple[float, float, float] | None = None
) -> Message:
    """Tool position in cm, mode, busy, then the tool's yaw, tilt_x and tilt_y in degrees.

    Takes metres and radians. + 0.0 turns -0.0 into 0.0.
    """
    x, y, z = (round(units.cm(v), 2) + 0.0 for v in position)
    yaw, tx, ty = (round(units.deg(v), 2) + 0.0 for v in (angles or (0.0, 0.0, 0.0)))  # + 0.0 drops -0.0
    return Message("/state", (x, y, z, mode, int(busy), yaw, tx, ty))


def workspace_message(box_min, box_max) -> Message:
    """The workspace box in cm: min x y z, then max x y z. Takes metres."""
    return Message("/workspace", tuple(round(units.cm(v), 2) + 0.0 for v in (*box_min, *box_max)))


def status_message(text: str) -> Message:
    return Message("/status", (text,))


def touch_message(kind: str, force: float) -> Message:
    return Message("/touch", (kind, float(force)))


# Helpers


def _number(v: Any, address: str) -> float:
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise MessageError(f"{address} arguments must be finite numbers")
    return float(v)


def _name(v: Any, address: str) -> str:
    if not isinstance(v, str) or not v.strip():
        raise MessageError(f"{address} name must be text")
    if len(v) > MAX_NAME_LENGTH:
        raise MessageError(f"{address} name is longer than {MAX_NAME_LENGTH} characters")
    return v.strip()


def _speed(v: float, address: str) -> float:
    if not 0.0 < v <= 1.0:
        raise MessageError(f"{address} speed must be above 0 and at most 1, a share of the speed cap")
    return v


def _no_args(msg: Message) -> None:
    if msg.args:
        raise MessageError(f"{msg.address} takes no arguments")


def gripper_message(closed: float, holding: bool, moving: bool, ready: bool) -> Message:
    """Opening (0 open, 1 closed), holding an object, moving, ready for moves."""
    return Message("/gripper/state", (round(closed, 3), int(holding), int(moving), int(ready)))
