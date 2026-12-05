"""Parse, validate, and encode bridge messages.

OSC and WebSocket carry the same messages. WebSocket frames are JSON objects
with an `address` and an `args` array, for example
`{"address": "/target", "args": [0.5, 0.5, 0.2]}`.

Targets arrive as 0 to 1 values on each axis of the workspace box. They stay
normalized here and are converted to metres in one place, `Workspace.from_normalized`.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass
from typing import Any, Union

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
    normalized: tuple[float, float, float]


@dataclass(frozen=True)
class Pose:
    name: str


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


Command = Union[Target, Pose, ClipPlay, ClipStop, Stop, Resume]


def parse_command(msg: Message) -> Command:
    a = msg.args
    match msg.address:
        case "/target":
            if len(a) != 3:
                raise MessageError("/target needs 3 numbers: x y z, each 0 to 1")
            return Target(tuple(_number(v, "/target") for v in a))  # type: ignore[arg-type]
        case "/pose":
            if len(a) != 1:
                raise MessageError("/pose needs 1 argument: the pose name")
            return Pose(_name(a[0], "/pose"))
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


def state_message(normalized: tuple[float, float, float], mode: str, busy: bool) -> Message:
    x, y, z = (round(v, 5) for v in normalized)
    return Message("/state", (x, y, z, mode, int(busy)))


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


def _no_args(msg: Message) -> None:
    if msg.args:
        raise MessageError(f"{msg.address} takes no arguments")
