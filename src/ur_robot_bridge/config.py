"""Load and validate the per-arm config file.

The file is in centimetres, degrees and seconds, in the robot base frame,
since people write it. Loading converts everything to metres and radians, so
Config holds SI values like the rest of the code. Poses and offsets are
[x, y, z, rx, ry, rz], rotation as an axis-angle vector.
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from . import units

Vec3 = tuple[float, float, float]
Pose6 = tuple[float, float, float, float, float, float]

# Course defaults, in the config file's units: centimetres, degrees, seconds.
# A config may tighten these freely. Looser values load, but each one produces
# a warning that the status window shows.
COURSE_DEFAULTS = {
    "max_speed": 25.0,  # cm/s
    "max_accel": 50.0,  # cm/s^2
    "approach_speed": 5.0,  # cm/s
    "max_step": 5.0,  # cm
    "watchdog_ms": 250,
    "max_angular_speed": 17.0,  # deg/s
    "max_angular_accel": 57.0,  # deg/s^2
    "max_joint_speed": 28.0,  # deg/s
    "max_joint_accel": 57.0,  # deg/s^2
    "max_follow_joint_speed": 90.0,  # deg/s, each joint, for /target and /move
    "max_yaw": 90.0,  # deg
    "max_tilt": 30.0,  # deg
    "max_look_turn": 90.0,  # deg, set by the maintainer so the arm can point sideways at people
}

# Where phones meet the bridge, and the page the window's code opens. PHONE_SERVER
# is Atelier 1's for now. docs/PHONES_SERVER.md says how to give the robots their own.
PHONE_SERVER = "https://p5-phone-share.npuckett.workers.dev"
PHONE_PAGE = "https://digitalfuturesocadu.github.io/ur-robot-bridge/remote/"

# What each limit's file unit is worth in the code's units.
LIMIT_SCALE = {
    "max_speed": units.CM,
    "max_accel": units.CM,
    "approach_speed": units.CM,
    "max_step": units.CM,
    "watchdog_ms": 1.0,
    "max_angular_speed": units.DEG,
    "max_angular_accel": units.DEG,
    "max_joint_speed": units.DEG,
    "max_joint_accel": units.DEG,
    "max_follow_joint_speed": units.DEG,
    "max_yaw": units.DEG,
    "max_tilt": units.DEG,
    "max_look_turn": units.DEG,
}
_SI = {k: v * LIMIT_SCALE[k] for k, v in COURSE_DEFAULTS.items()}

# The smallest box side that can be meant. A config still written in metres
# reads as a box of a few centimetres, and is refused.
MIN_BOX_SIDE_CM = 10.0

# Where clips go when the config does not say.
# Gripper caps, in the config file's units. Low on purpose: fingers can pinch.
GRIPPER_DEFAULTS = {"max_speed": 10.0, "max_force": 40.0}  # cm/s, N

DEFAULT_CLIPS_FOLDER = "~/Documents/ur-robot-bridge/clips"
MAX_CLIP_SECONDS = 60.0

# Below this clearance between the box floor and the table top, warn.
TABLE_CLEARANCE_WARN = 0.05

LOOPBACK = {"127.0.0.1", "localhost", "::1"}


class ConfigError(ValueError):
    """The config file is missing a value or has one that cannot be used."""


@dataclass(frozen=True)
class RobotConfig:
    name: str
    host: str
    sim_host: str
    target: str

    @property
    def address(self) -> str:
        """The host the bridge will connect to, from `target`."""
        return self.host if self.target == "robot" else self.sim_host

    @property
    def is_local_sim(self) -> bool:
        """URSim on this computer. A simulator's setting with another address could reach an arm."""
        return self.target == "sim" and self.sim_host in LOOPBACK


@dataclass(frozen=True)
class ToolConfig:
    tcp_offset: Pose6
    orientation: Vec3


@dataclass(frozen=True)
class LimitsConfig:
    table_z: float
    box_min: Vec3
    box_max: Vec3
    # Metres, radians and seconds here. The file gives them in cm and degrees.
    max_speed: float = _SI["max_speed"]  # m/s
    max_accel: float = _SI["max_accel"]  # m/s^2
    approach_speed: float = _SI["approach_speed"]  # m/s
    max_step: float = _SI["max_step"]  # m
    watchdog_ms: int = int(_SI["watchdog_ms"])
    max_angular_speed: float = _SI["max_angular_speed"]  # rad/s, tool orientation
    max_angular_accel: float = _SI["max_angular_accel"]  # rad/s^2
    max_joint_speed: float = _SI["max_joint_speed"]  # rad/s, each joint, clips only
    max_joint_accel: float = _SI["max_joint_accel"]  # rad/s^2, each joint, clips only
    # rad/s, each joint, for /target and /move. Joint speeds there follow from
    # the tool's speed, and only climb past this near a straight arm.
    max_follow_joint_speed: float = _SI["max_follow_joint_speed"]
    max_yaw: float = _SI["max_yaw"]  # rad, turn either way from tool.orientation
    max_tilt: float = _SI["max_tilt"]  # rad, tilt about base x or y from tool.orientation
    max_look_turn: float = _SI["max_look_turn"]  # rad, how far /look may turn the tool from rest

    @property
    def watchdog_s(self) -> float:
        return self.watchdog_ms / 1000.0


@dataclass(frozen=True)
class TableConfig:
    """The work surface around the arm, centred on its base. Drawn in the window, never a limit."""

    # Metres here. The file gives them in cm. The defaults are the course's work surface.
    size: tuple[float, float] = (2.44, 2.44)  # along x and y
    hole: float = 0.24  # diameter of the hole the base comes up through, 0 for none


@dataclass(frozen=True)
class FilterConfig:
    min_cutoff: float = 1.0
    beta: float = 0.5
    d_cutoff: float = 1.0


LOOK_AXES = ("+x", "-x", "+y", "-y", "+z", "-z")


@dataclass(frozen=True)
class LookConfig:
    # Metres here. The file gives them in cm.
    pivot_height: float = 0.9  # /look places the tool on a line from this point above the base
    axis: str = "+z"  # the tool axis that points at the look point, until changed
    object_length: float = 0.0  # how far a held object reaches past the gripper tip along the axis


@dataclass(frozen=True)
class ServoConfig:
    rate_hz: float = 250.0
    lookahead: float = 0.1
    gain: float = 300.0

    @property
    def dt(self) -> float:
        return 1.0 / self.rate_hz


@dataclass(frozen=True)
class PortsConfig:
    osc_in: int = 9000
    osc_out: int = 9001
    http: int = 8765


@dataclass(frozen=True)
class NetworkConfig:
    bind: str = "127.0.0.1"
    # Web page origins, beyond local pages and the p5.js editor, that may open
    # a WebSocket to the bridge. For example "https://example.github.io".
    allowed_origins: tuple[str, ...] = ()


@dataclass(frozen=True)
class PhonesConfig:
    """Whether the window can let phones in. Nothing connects until someone presses the button."""

    enabled: bool = True
    server: str = PHONE_SERVER
    page: str = PHONE_PAGE


@dataclass(frozen=True)
class ClipsConfig:
    folder: Path
    max_seconds: float = MAX_CLIP_SECONDS


@dataclass(frozen=True)
class GripperConfig:
    enabled: bool = False
    model: str = "2F-140"
    max_speed: float = GRIPPER_DEFAULTS["max_speed"] * units.CM  # m/s, finger closing speed
    max_force: float = GRIPPER_DEFAULTS["max_force"]  # N, grip force


@dataclass(frozen=True)
class Config:
    robot: RobotConfig
    tool: ToolConfig
    limits: LimitsConfig
    table: TableConfig = field(default_factory=TableConfig)
    filter: FilterConfig = field(default_factory=FilterConfig)
    servo: ServoConfig = field(default_factory=ServoConfig)
    ports: PortsConfig = field(default_factory=PortsConfig)
    network: NetworkConfig = field(default_factory=NetworkConfig)
    clips: ClipsConfig = field(default_factory=lambda: ClipsConfig(Path(DEFAULT_CLIPS_FOLDER).expanduser()))
    gripper: GripperConfig = field(default_factory=GripperConfig)
    look: LookConfig = field(default_factory=LookConfig)
    phones: PhonesConfig = field(default_factory=PhonesConfig)
    warnings: tuple[str, ...] = ()


def load_config(path: str | Path) -> Config:
    """Read a TOML config file and return a validated Config."""
    path = Path(path)
    try:
        with path.open("rb") as f:
            data = tomllib.load(f)
    except FileNotFoundError:
        raise ConfigError(f"Config file not found: {path}") from None
    except tomllib.TOMLDecodeError as e:
        raise ConfigError(f"Config file {path} is not valid TOML: {e}") from None
    return parse_config(data, base_dir=path.resolve().parent)


def parse_config(data: dict[str, Any], base_dir: Path | None = None) -> Config:
    """Validate a config already parsed from TOML.

    A relative clips folder is taken from base_dir, the config file's folder.
    """
    known = {"robot", "tool", "limits", "table", "filter", "servo", "ports", "network", "clips", "gripper", "look", "phones"}
    _no_unknown("", data, known)
    for required in ("robot", "tool", "limits"):
        if required not in data:
            raise ConfigError(f"Missing [{required}] section")

    robot = _robot(_table(data, "robot"))
    tool = _tool(_table(data, "tool"))
    limits, warnings = _limits(_table(data, "limits"))
    work_table = _work_table(_table(data, "table"))
    filt = _filter(_table(data, "filter"))
    servo = _servo(_table(data, "servo"))
    ports = _ports(_table(data, "ports"))
    network = _network(_table(data, "network"))
    clips = _clips(_table(data, "clips"), robot.name, base_dir or Path.cwd())
    gripper, gripper_warnings = _gripper(_table(data, "gripper"))
    look = _look(_table(data, "look"))
    phones = _phones(_table(data, "phones"))
    warnings += gripper_warnings
    clearance = limits.box_min[2] - limits.table_z
    if clearance < TABLE_CLEARANCE_WARN:
        warnings.append(
            f"The box floor is {units.cm_text(clearance)} above the table top. "
            "Check that the gripper clears the table."
        )
    return Config(robot, tool, limits, work_table, filt, servo, ports, network, clips, gripper, look, phones, tuple(warnings))


# Sections


def _robot(t: dict[str, Any]) -> RobotConfig:
    _no_unknown("robot", t, {"name", "host", "sim_host", "target"})
    name = _str(t, "robot", "name", default="arm")
    host = _str(t, "robot", "host", default="")
    sim_host = _str(t, "robot", "sim_host", default="127.0.0.1")
    target = _str(t, "robot", "target", default="sim")
    if target not in ("sim", "robot"):
        raise ConfigError('robot.target must be "sim" or "robot"')
    if target == "robot" and not host:
        raise ConfigError('robot.target is "robot" but robot.host is empty')
    if target == "sim" and not sim_host:
        raise ConfigError('robot.target is "sim" but robot.sim_host is empty')
    return RobotConfig(name, host, sim_host, target)


def _tool(t: dict[str, Any]) -> ToolConfig:
    _no_unknown("tool", t, {"tcp_offset", "orientation"})
    offset = _vec(t, "tool", "tcp_offset", 6)
    if math.dist(offset[:3], (0.0, 0.0, 0.0)) > 50.0:
        raise ConfigError("tool.tcp_offset is more than 50 cm from the flange. Check the units are centimetres.")
    if 0.0 < math.dist(offset[:3], (0.0, 0.0, 0.0)) < 1.0:
        raise ConfigError(
            "tool.tcp_offset is less than 1 cm from the flange. The config is in centimetres now; "
            "a value in metres needs multiplying by 100."
        )
    if math.dist(offset[3:], (0.0, 0.0, 0.0)) > 360.0 + 1e-6:
        raise ConfigError("tool.tcp_offset turns more than 360 degrees. Check the units are degrees.")
    orientation = _vec(t, "tool", "orientation", 3)
    if math.dist(orientation, (0.0, 0.0, 0.0)) > 360.0 + 1e-6:
        raise ConfigError("tool.orientation is longer than 360 degrees. Check the units are degrees.")
    if 0.0 < math.dist(orientation, (0.0, 0.0, 0.0)) < 7.0:
        raise ConfigError(
            "tool.orientation is under 7 degrees. The config is in degrees now; a value in radians "
            "needs converting, so pointing down is [180, 0, 0]."
        )
    tcp = (*(units.m(v) for v in offset[:3]), *(units.rad(v) for v in offset[3:]))
    return ToolConfig(tcp, tuple(units.rad(v) for v in orientation))  # type: ignore[arg-type]


def _limits(t: dict[str, Any]) -> tuple[LimitsConfig, list[str]]:
    """Read the limits in centimetres and degrees, and return them in metres and radians."""
    fields = {"table_z", "box_min", "box_max", *COURSE_DEFAULTS}
    _no_unknown("limits", t, fields)
    for required in ("table_z", "box_min", "box_max"):
        if required not in t:
            raise ConfigError(f"Missing limits.{required}. It is set per arm.")
    table_z = _num(t, "limits", "table_z")
    box_min = _vec(t, "limits", "box_min", 3)
    box_max = _vec(t, "limits", "box_max", 3)
    for axis, lo, hi in zip("xyz", box_min, box_max):
        if not lo < hi:
            raise ConfigError(f"limits.box_min.{axis} must be less than limits.box_max.{axis}")
        if hi - lo < MIN_BOX_SIDE_CM:
            raise ConfigError(
                f"The box is only {hi - lo:g} cm along {axis}. The config is in centimetres now; "
                "a box written in metres needs multiplying by 100."
            )
    if box_min[2] <= table_z:
        raise ConfigError("limits.box_min z must be above limits.table_z")

    values = {k: _num(t, "limits", k, default=v) for k, v in COURSE_DEFAULTS.items()}
    for k, v in values.items():
        if v <= 0:
            raise ConfigError(f"limits.{k} must be greater than 0")
    if values["approach_speed"] > values["max_speed"]:
        raise ConfigError("limits.approach_speed must not exceed limits.max_speed")
    warnings = [
        f"limits.{k} is {values[k]:g}, looser than the course default of {default:g}."
        for k, default in COURSE_DEFAULTS.items()
        if values[k] > default
    ]
    si = {k: v * LIMIT_SCALE[k] for k, v in values.items()}
    si["watchdog_ms"] = int(values["watchdog_ms"])
    limits = LimitsConfig(
        units.m(table_z),
        tuple(units.m(v) for v in box_min),  # type: ignore[arg-type]
        tuple(units.m(v) for v in box_max),  # type: ignore[arg-type]
        **si,  # type: ignore[arg-type]
    )
    return limits, warnings


def _work_table(t: dict[str, Any]) -> TableConfig:
    """Read [table] in centimetres, and return it in metres."""
    _no_unknown("table", t, {"size", "hole"})
    d = TableConfig()
    size = _vec(t, "table", "size", 2) if "size" in t else tuple(units.cm(v) for v in d.size)
    hole = _num(t, "table", "hole", default=units.cm(d.hole))
    if min(size) < 10.0:
        raise ConfigError("table.size must be at least 10 cm each way. Check the units are centimetres.")
    if not 0 <= hole < min(size):
        raise ConfigError("table.hole must be 0 or more, and smaller than the table")
    return TableConfig((units.m(size[0]), units.m(size[1])), units.m(hole))


def _filter(t: dict[str, Any]) -> FilterConfig:
    _no_unknown("filter", t, {"min_cutoff", "beta", "d_cutoff"})
    d = FilterConfig()
    min_cutoff = _num(t, "filter", "min_cutoff", default=d.min_cutoff)
    beta = _num(t, "filter", "beta", default=d.beta)
    d_cutoff = _num(t, "filter", "d_cutoff", default=d.d_cutoff)
    if min_cutoff <= 0 or d_cutoff <= 0 or beta < 0:
        raise ConfigError("filter cutoffs must be greater than 0 and beta at least 0")
    return FilterConfig(min_cutoff, beta, d_cutoff)


def _look(t: dict[str, Any]) -> LookConfig:
    """Read [look] in centimetres, and return it in metres."""
    _no_unknown("look", t, {"pivot_height", "axis", "object_length"})
    d = LookConfig()
    pivot = _num(t, "look", "pivot_height", default=units.cm(d.pivot_height))
    axis = _str(t, "look", "axis", default=d.axis)
    length = _num(t, "look", "object_length", default=units.cm(d.object_length))
    if pivot <= 0:
        raise ConfigError("look.pivot_height must be greater than 0")
    if axis not in LOOK_AXES:
        raise ConfigError(f"look.axis must be one of {', '.join(LOOK_AXES)}")
    if length < 0:
        raise ConfigError("look.object_length must be 0 or more")
    return LookConfig(units.m(pivot), axis, units.m(length))


def _servo(t: dict[str, Any]) -> ServoConfig:
    _no_unknown("servo", t, {"rate_hz", "lookahead", "gain"})
    d = ServoConfig()
    rate = _num(t, "servo", "rate_hz", default=d.rate_hz)
    lookahead = _num(t, "servo", "lookahead", default=d.lookahead)
    gain = _num(t, "servo", "gain", default=d.gain)
    if not 1 <= rate <= 500:
        raise ConfigError("servo.rate_hz must be between 1 and 500")
    # Ranges accepted by servoL on PolyScope 5.26.
    if not 0.01 <= lookahead <= 0.2:
        raise ConfigError("servo.lookahead must be between 0.01 and 0.2 s")
    if not 100 <= gain <= 2000:
        raise ConfigError("servo.gain must be between 100 and 2000")
    return ServoConfig(rate, lookahead, gain)


def _ports(t: dict[str, Any]) -> PortsConfig:
    _no_unknown("ports", t, {"osc_in", "osc_out", "http"})
    d = PortsConfig()
    ports = {k: int(_num(t, "ports", k, default=getattr(d, k))) for k in ("osc_in", "osc_out", "http")}
    for k, v in ports.items():
        if not 1024 <= v <= 65535:
            raise ConfigError(f"ports.{k} must be between 1024 and 65535")
    if len(set(ports.values())) != len(ports):
        raise ConfigError("ports must all be different")
    return PortsConfig(**ports)


def _network(t: dict[str, Any]) -> NetworkConfig:
    _no_unknown("network", t, {"bind", "allowed_origins"})
    bind = _str(t, "network", "bind", default="127.0.0.1")
    if bind not in LOOPBACK:
        raise ConfigError("network.bind must be localhost. Other addresses are not supported yet.")
    origins = t.get("allowed_origins", [])
    if not isinstance(origins, list) or not all(isinstance(o, str) for o in origins):
        raise ConfigError("network.allowed_origins must be a list of text")
    for o in origins:
        if not o.startswith(("http://", "https://")) or o.rstrip("/") != o or o.count("/") != 2:
            raise ConfigError(f'network.allowed_origins entry "{o}" must look like "https://example.org"')
    return NetworkConfig(bind, tuple(origins))


def _phones(t: dict[str, Any]) -> PhonesConfig:
    """The addresses are checked by phones.py, which also gets them from the command line."""
    _no_unknown("phones", t, {"enabled", "server", "page"})
    enabled = t.get("enabled", True)
    if not isinstance(enabled, bool):
        raise ConfigError("phones.enabled must be true or false")
    return PhonesConfig(
        enabled, _str(t, "phones", "server", default=PHONE_SERVER), _str(t, "phones", "page", default=PHONE_PAGE)
    )


def _clips(t: dict[str, Any], arm: str, base_dir: Path) -> ClipsConfig:
    _no_unknown("clips", t, {"folder", "max_seconds"})
    default = f"{DEFAULT_CLIPS_FOLDER}/{arm}"
    folder = Path(_str(t, "clips", "folder", default=default)).expanduser()
    if not folder.is_absolute():
        folder = base_dir / folder
    max_seconds = _num(t, "clips", "max_seconds", default=MAX_CLIP_SECONDS)
    if not 1.0 <= max_seconds <= MAX_CLIP_SECONDS:
        raise ConfigError(f"clips.max_seconds must be between 1 and {MAX_CLIP_SECONDS:.0f}")
    return ClipsConfig(folder, max_seconds)


def _gripper(t: dict[str, Any]) -> tuple[GripperConfig, list[str]]:
    from .gripper import MODELS

    _no_unknown("gripper", t, {"enabled", "model", *GRIPPER_DEFAULTS})
    enabled = t.get("enabled", False)
    if not isinstance(enabled, bool):
        raise ConfigError("gripper.enabled must be true or false")
    model = _str(t, "gripper", "model", default="2F-140")
    if model not in MODELS:
        raise ConfigError(f"gripper.model must be one of {', '.join(MODELS)}")
    m = MODELS[model]
    speed = _num(t, "gripper", "max_speed", default=GRIPPER_DEFAULTS["max_speed"])
    force = _num(t, "gripper", "max_force", default=GRIPPER_DEFAULTS["max_force"])
    lo, hi = units.cm(m.min_speed), units.cm(m.max_speed)
    if not lo - 1e-9 <= speed <= hi + 1e-9:
        raise ConfigError(f"gripper.max_speed must be between {lo:g} and {hi:g} cm/s for the {model}")
    if not m.min_force <= force <= m.max_force:
        raise ConfigError(f"gripper.max_force must be between {m.min_force:.0f} and {m.max_force:.0f} N for the {model}")
    warnings = [
        f"gripper.{k} is {v:g}, looser than the course default of {GRIPPER_DEFAULTS[k]:g}."
        for k, v in (("max_speed", speed), ("max_force", force))
        if v > GRIPPER_DEFAULTS[k]
    ]
    return GripperConfig(enabled, model, units.m(speed), force), warnings


# Field helpers


def _table(data: dict[str, Any], name: str) -> dict[str, Any]:
    t = data.get(name, {})
    if not isinstance(t, dict):
        raise ConfigError(f"[{name}] must be a table")
    return t


def _no_unknown(section: str, t: dict[str, Any], known: set[str]) -> None:
    unknown = sorted(set(t) - known)
    if unknown:
        where = f"[{section}]" if section else "the top level"
        raise ConfigError(f"Unknown setting in {where}: {', '.join(unknown)}")


def _num(t: dict[str, Any], section: str, key: str, default: float | None = None) -> float:
    if key not in t:
        if default is None:
            raise ConfigError(f"Missing {section}.{key}")
        return default
    v = t[key]
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise ConfigError(f"{section}.{key} must be a number")
    return float(v)


def _str(t: dict[str, Any], section: str, key: str, default: str) -> str:
    v = t.get(key, default)
    if not isinstance(v, str):
        raise ConfigError(f"{section}.{key} must be text")
    return v


def _vec(t: dict[str, Any], section: str, key: str, n: int) -> tuple[float, ...]:
    if key not in t:
        raise ConfigError(f"Missing {section}.{key}")
    v = t[key]
    if not isinstance(v, list) or len(v) != n:
        raise ConfigError(f"{section}.{key} must be a list of {n} numbers")
    out = []
    for x in v:
        if isinstance(x, bool) or not isinstance(x, (int, float)) or not math.isfinite(x):
            raise ConfigError(f"{section}.{key} must be a list of {n} numbers")
        out.append(float(x))
    return tuple(out)
