"""Load and validate the per-arm config file.

Units are SI and robot-native: metres, radians, seconds. Poses and offsets are
[x, y, z, rx, ry, rz] in the robot base frame, rotation as an axis-angle vector.
"""

from __future__ import annotations

import math
import tomllib
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

Vec3 = tuple[float, float, float]
Pose6 = tuple[float, float, float, float, float, float]

# Course defaults. A config may tighten these freely. Looser values load, but
# each one produces a warning that the status window shows.
COURSE_DEFAULTS = {
    "max_speed": 0.25,
    "max_accel": 0.5,
    "approach_speed": 0.05,
    "max_step": 0.05,
    "watchdog_ms": 250,
    "max_angular_speed": 0.3,
    "max_angular_accel": 1.0,
    "max_joint_speed": 0.5,
    "max_joint_accel": 1.0,
    "max_yaw": 1.5708,
    "max_tilt": 0.5236,
}

# Where clips go when the config does not say.
# Gripper caps. Low on purpose: fingers can pinch.
GRIPPER_DEFAULTS = {"max_speed": 0.1, "max_force": 40.0}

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


@dataclass(frozen=True)
class ToolConfig:
    tcp_offset: Pose6
    orientation: Vec3


@dataclass(frozen=True)
class LimitsConfig:
    table_z: float
    box_min: Vec3
    box_max: Vec3
    max_speed: float = COURSE_DEFAULTS["max_speed"]
    max_accel: float = COURSE_DEFAULTS["max_accel"]
    approach_speed: float = COURSE_DEFAULTS["approach_speed"]
    max_step: float = COURSE_DEFAULTS["max_step"]
    watchdog_ms: int = COURSE_DEFAULTS["watchdog_ms"]
    max_angular_speed: float = COURSE_DEFAULTS["max_angular_speed"]  # rad/s, tool orientation
    max_angular_accel: float = COURSE_DEFAULTS["max_angular_accel"]  # rad/s^2
    max_joint_speed: float = COURSE_DEFAULTS["max_joint_speed"]  # rad/s, each joint, clips only
    max_joint_accel: float = COURSE_DEFAULTS["max_joint_accel"]  # rad/s^2, each joint, clips only
    max_yaw: float = COURSE_DEFAULTS["max_yaw"]  # rad, turn either way from tool.orientation
    max_tilt: float = COURSE_DEFAULTS["max_tilt"]  # rad, tilt about base x or y from tool.orientation

    @property
    def watchdog_s(self) -> float:
        return self.watchdog_ms / 1000.0


@dataclass(frozen=True)
class FilterConfig:
    min_cutoff: float = 1.0
    beta: float = 0.5
    d_cutoff: float = 1.0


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
class ClipsConfig:
    folder: Path
    max_seconds: float = MAX_CLIP_SECONDS


@dataclass(frozen=True)
class GripperConfig:
    enabled: bool = False
    model: str = "2F-140"
    max_speed: float = GRIPPER_DEFAULTS["max_speed"]  # m/s, finger closing speed
    max_force: float = GRIPPER_DEFAULTS["max_force"]  # N, grip force


@dataclass(frozen=True)
class Config:
    robot: RobotConfig
    tool: ToolConfig
    limits: LimitsConfig
    filter: FilterConfig = field(default_factory=FilterConfig)
    servo: ServoConfig = field(default_factory=ServoConfig)
    ports: PortsConfig = field(default_factory=PortsConfig)
    network: NetworkConfig = field(default_factory=NetworkConfig)
    clips: ClipsConfig = field(default_factory=lambda: ClipsConfig(Path(DEFAULT_CLIPS_FOLDER).expanduser()))
    gripper: GripperConfig = field(default_factory=GripperConfig)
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
    known = {"robot", "tool", "limits", "filter", "servo", "ports", "network", "clips", "gripper"}
    _no_unknown("", data, known)
    for required in ("robot", "tool", "limits"):
        if required not in data:
            raise ConfigError(f"Missing [{required}] section")

    robot = _robot(_table(data, "robot"))
    tool = _tool(_table(data, "tool"))
    limits = _limits(_table(data, "limits"))
    filt = _filter(_table(data, "filter"))
    servo = _servo(_table(data, "servo"))
    ports = _ports(_table(data, "ports"))
    network = _network(_table(data, "network"))
    clips = _clips(_table(data, "clips"), robot.name, base_dir or Path.cwd())
    gripper = _gripper(_table(data, "gripper"))

    warnings = _looser_than_defaults(limits)
    for k, default in GRIPPER_DEFAULTS.items():
        if getattr(gripper, k) > default:
            warnings.append(f"gripper.{k} is {getattr(gripper, k)}, looser than the course default of {default}.")
    clearance = limits.box_min[2] - limits.table_z
    if clearance < TABLE_CLEARANCE_WARN:
        warnings.append(
            f"The box floor is {clearance * 1000:.0f} mm above the table top. "
            "Check that the gripper clears the table."
        )
    return Config(robot, tool, limits, filt, servo, ports, network, clips, gripper, tuple(warnings))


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
    if math.dist(offset[:3], (0.0, 0.0, 0.0)) > 0.5:
        raise ConfigError("tool.tcp_offset is more than 0.5 m from the flange. Check the units are metres.")
    orientation = _vec(t, "tool", "orientation", 3)
    if math.dist(orientation, (0.0, 0.0, 0.0)) > 2 * math.pi + 1e-6:
        raise ConfigError("tool.orientation is longer than 2 pi. Check the units are radians.")
    return ToolConfig(offset, orientation)  # type: ignore[arg-type]


def _limits(t: dict[str, Any]) -> LimitsConfig:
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
    if box_min[2] <= table_z:
        raise ConfigError("limits.box_min z must be above limits.table_z")

    values = {k: _num(t, "limits", k, default=v) for k, v in COURSE_DEFAULTS.items()}
    for k, v in values.items():
        if v <= 0:
            raise ConfigError(f"limits.{k} must be greater than 0")
    if values["approach_speed"] > values["max_speed"]:
        raise ConfigError("limits.approach_speed must not exceed limits.max_speed")
    values["watchdog_ms"] = int(values["watchdog_ms"])
    return LimitsConfig(table_z, box_min, box_max, **values)  # type: ignore[arg-type]


def _filter(t: dict[str, Any]) -> FilterConfig:
    _no_unknown("filter", t, {"min_cutoff", "beta", "d_cutoff"})
    d = FilterConfig()
    min_cutoff = _num(t, "filter", "min_cutoff", default=d.min_cutoff)
    beta = _num(t, "filter", "beta", default=d.beta)
    d_cutoff = _num(t, "filter", "d_cutoff", default=d.d_cutoff)
    if min_cutoff <= 0 or d_cutoff <= 0 or beta < 0:
        raise ConfigError("filter cutoffs must be greater than 0 and beta at least 0")
    return FilterConfig(min_cutoff, beta, d_cutoff)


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


def _gripper(t: dict[str, Any]) -> GripperConfig:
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
    if not m.min_speed <= speed <= m.max_speed:
        raise ConfigError(f"gripper.max_speed must be between {m.min_speed} and {m.max_speed} m/s for the {model}")
    if not m.min_force <= force <= m.max_force:
        raise ConfigError(f"gripper.max_force must be between {m.min_force:.0f} and {m.max_force:.0f} N for the {model}")
    return GripperConfig(enabled, model, speed, force)


def _looser_than_defaults(limits: LimitsConfig) -> list[str]:
    out = []
    for k, default in COURSE_DEFAULTS.items():
        value = getattr(limits, k)
        if value > default:
            out.append(f"limits.{k} is {value}, looser than the course default of {default}.")
    return out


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
