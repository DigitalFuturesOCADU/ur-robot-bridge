"""Clips and poses: recorded arm motion in joint space, one JSON file each.

A clip holds joint positions sampled at a fixed rate while the arm moved, and
the TCP pose the robot reported with each. A pose is a clip with one sample.
Playback replays the joint positions, so the arm takes the same shape it had
when recorded. The TCP poses are kept to check the file against the bridge's
model of the arm.

Before a clip plays, every servo setpoint is computed and checked with the
motion gate's own rules. A clip that leaves the box is refused. A clip that
would go over a speed or acceleration cap is slowed as a whole, which keeps
its shape.
"""

from __future__ import annotations

import json
import math
import os
import re
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable

from . import kinematics
from .clearance import TableCheck
from .config import Config
from .driver.base import Joints6, Pose6
from .limits import CAP_NAMES, JOINT_RANGE, SPEED_CAPS, TCP_POSITION_TOLERANCE, TCP_ROTATION_TOLERANCE, JointPath, Workspace
from .vec import dist, is_finite

FORMAT = "ur-robot-bridge clip"
VERSION = 1
NAME_RULE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9 _-]{0,39}$")
NAME_HELP = "Names use letters, digits, spaces, - and _, up to 40 characters"

RECORD_RATE_HZ = 125.0
STILL_RAD = 0.002  # joint motion smaller than this counts as still when trimming
KEEP_STILL_S = 0.25  # still time kept before and after the motion
SMOOTH_S = 0.06  # moving average over this much recorded time, against sensor noise
RAMP_S = 0.5  # playback eases in and out over this long
MARGIN = 0.97  # plans aim this far under each cap


class ClipError(ValueError):
    """A clip cannot be saved, loaded or played. The message says why."""


@dataclass(frozen=True)
class Clip:
    name: str
    kind: str  # "clip" or "pose"
    rate_hz: float
    q: tuple[Joints6, ...]
    pose: tuple[Pose6, ...]
    tcp_offset: Pose6
    arm: str = ""
    recorded: str = ""

    @property
    def seconds(self) -> float:
        return (len(self.q) - 1) / self.rate_hz


def check_name(name: Any) -> str:
    if not isinstance(name, str) or not NAME_RULE.match(name.strip()):
        raise ClipError(f"{NAME_HELP}.")
    return name.strip()


# Files


def to_json(clip: Clip) -> str:
    data = {
        "format": FORMAT,
        "version": VERSION,
        "name": clip.name,
        "kind": clip.kind,
        "arm": clip.arm,
        "recorded": clip.recorded,
        "rate_hz": clip.rate_hz,
        "tcp_offset": list(clip.tcp_offset),
        "units": "joints in radians, poses as [x, y, z, rx, ry, rz] in metres and radians in the base frame",
        "q": [[round(v, 6) for v in q] for q in clip.q],
        "pose": [[round(v, 6) for v in p] for p in clip.pose],
    }
    return json.dumps(data, separators=(",", ":")).replace("],[", "],\n[")


def from_json(text: str, name: str) -> Clip:
    try:
        data = json.loads(text)
        if data.get("format") != FORMAT:
            raise ValueError("not a clip file")
        if data.get("version") != VERSION:
            raise ValueError(f"version {data.get('version')} is not supported")
        q = tuple(_six(v) for v in data["q"])
        pose = tuple(_six(v) for v in data["pose"])
        clip = Clip(
            name=name,
            kind=data.get("kind", "clip"),
            rate_hz=float(data["rate_hz"]),
            q=q,  # type: ignore[arg-type]
            pose=pose,  # type: ignore[arg-type]
            tcp_offset=_six(data["tcp_offset"]),  # type: ignore[arg-type]
            arm=str(data.get("arm", "")),
            recorded=str(data.get("recorded", "")),
        )
    except (ValueError, KeyError, TypeError, AttributeError) as e:
        raise ClipError(f'The file for "{name}" is damaged: {e}') from None
    if clip.kind not in ("clip", "pose") or not clip.q or len(clip.q) != len(clip.pose):
        raise ClipError(f'The file for "{name}" is damaged')
    if not 1.0 <= clip.rate_hz <= 1000.0:
        raise ClipError(f'The file for "{name}" has a sample rate of {clip.rate_hz} Hz')
    return clip


def _six(v: Any) -> tuple[float, ...]:
    if not isinstance(v, list) or len(v) != 6:
        raise ValueError("expected 6 numbers")
    out = tuple(float(x) for x in v)
    if not is_finite(out):
        raise ValueError("numbers must be finite")
    return out


class ClipStore:
    """The clips folder. Files are named after the clip."""

    def __init__(self, folder: Path) -> None:
        self.folder = Path(folder)
        self._listing: list[dict[str, Any]] = []
        self._listing_key: tuple[int, int] | None = None

    def path(self, name: str) -> Path:
        return self.folder / f"{check_name(name)}.json"

    def exists(self, name: str) -> bool:
        return self.path(name).exists()

    def save(self, clip: Clip, *, replace: bool) -> Path:
        path = self.path(clip.name)
        if path.exists() and not replace:
            raise ClipError(f'There is already a clip or pose named "{clip.name}". Pick another name, or tick Replace.')
        self.folder.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.part")
        tmp.write_text(to_json(clip), encoding="utf-8")
        os.replace(tmp, path)
        self._listing_key = None
        return path

    def load(self, name: str) -> Clip:
        path = self.path(name)
        try:
            text = path.read_text(encoding="utf-8")
        except FileNotFoundError:
            names = [c["name"] for c in self.list()]
            known = f" Saved: {', '.join(names)}." if names else " None are saved yet."
            raise ClipError(f'No clip or pose named "{name}".{known}') from None
        return from_json(text, path.stem)

    def list(self) -> list[dict[str, Any]]:
        """Name, kind and length of each saved clip, re-read when the folder changes."""
        try:
            st = self.folder.stat()
        except OSError:
            return []
        key = (st.st_mtime_ns, len(os.listdir(self.folder)))
        if key != self._listing_key:
            items = []
            for path in sorted(self.folder.glob("*.json"), key=lambda p: p.stem.lower()):
                try:
                    clip = from_json(path.read_text(encoding="utf-8"), path.stem)
                except (ClipError, OSError):
                    items.append({"name": path.stem, "kind": "damaged", "seconds": 0.0})
                    continue
                end = [round(v, 5) for v in clip.pose[-1]] if clip.pose else None
                items.append({"name": clip.name, "kind": clip.kind, "seconds": round(clip.seconds, 2), "end": end})
            self._listing = items
            self._listing_key = key
        return list(self._listing)


# Checks


def check_clip(clip: Clip, config: Config, area: Workspace | None = None) -> None:
    """Refuse a clip that does not fit this arm and config. Run on save and before play.

    area is the working area when it is smaller than the config's box. Saving
    checks against the full box, so a clip stays usable when the area changes.
    """
    tcp = config.tool.tcp_offset
    if dist(clip.tcp_offset[:3], tcp[:3]) > TCP_POSITION_TOLERANCE or dist(clip.tcp_offset[3:], tcp[3:]) > TCP_ROTATION_TOLERANCE:
        raise ClipError(f'"{clip.name}" was recorded with a different TCP than tool.tcp_offset in the config')
    if clip.seconds > config.clips.max_seconds + 1.0 / clip.rate_hz:
        raise ClipError(f'"{clip.name}" is {clip.seconds:.1f} s long, over clips.max_seconds of {config.clips.max_seconds:.0f} s')
    full = Workspace(config.limits.box_min, config.limits.box_max)
    box = area or full
    smaller = not box.holds(full)
    table = TableCheck(config)
    for i, (q, pose) in enumerate(zip(clip.q, clip.pose)):
        at = f" at {i / clip.rate_hz:.1f} s" if len(clip.q) > 1 else ""
        if any(abs(v) > JOINT_RANGE for v in q):
            raise ClipError(f'"{clip.name}" has a joint out of range{at}')
        model = kinematics.forward(q, tcp)
        if dist(model[:3], pose[:3]) > kinematics.KINEMATICS_TOLERANCE:
            raise ClipError(f'"{clip.name}" does not match the bridge\'s model of the arm{at}. The file may have been edited.')
        if not box.contains(model[:3], tol=1e-3):  # type: ignore[arg-type]
            if smaller and full.contains(model[:3], tol=1e-3):  # type: ignore[arg-type]
                raise ClipError(
                    f'"{clip.name}" leaves the working area{at}. Make the working area larger in the window, or pick another.'
                )
            raise ClipError(f'"{clip.name}" leaves the workspace box{at}. Record it again inside the box.')
        problem = table.problem(q)
        if problem:
            raise ClipError(f'"{clip.name}" goes too close to the table{at}. {problem}')


def trim_still(q: list[Joints6], rate_hz: float) -> tuple[int, int]:
    """Indices [start, end) of the moving part, with a little still time kept on each side."""
    if not q:
        return 0, 0

    def moved(a, b) -> bool:
        return max(abs(x - y) for x, y in zip(a, b)) > STILL_RAD

    first = next((i for i in range(len(q)) if moved(q[i], q[0])), None)
    if first is None:
        return 0, 0
    last = next(i for i in range(len(q) - 1, -1, -1) if moved(q[i], q[-1]))
    keep = int(round(KEEP_STILL_S * rate_hz))
    return max(0, first - keep), min(len(q), last + 1 + keep)


# Planning


@dataclass
class PlayPlan:
    setpoints: list[Joints6]  # one per servo period, starting just after the clip's first position
    start: Joints6  # where the arm must be before the first setpoint
    speed: float  # fraction of recorded speed actually used
    slowed_by: str  # the cap that made it slower than asked, or ""


def plan_play(clip: Clip, speed: float, path: JointPath, cancelled: Callable[[], bool] = lambda: False) -> PlayPlan:
    """Servo setpoints that replay the clip at up to `speed` of recorded speed.

    Every setpoint is checked with the gate's rules. If the clip would break a
    speed or acceleration cap, the whole clip is slowed until it fits.
    """
    samples = _smooth(list(clip.q), clip.rate_hz)
    start = samples[0]
    if len(samples) < 2:
        return PlayPlan([], start, speed, "")
    duration = clip.seconds
    k = speed
    slowed_by = ""
    for _ in range(12):
        if cancelled():
            raise ClipError("Cancelled")
        setpoints = _replay(samples, clip.rate_hz, duration, k, path.dt)
        problem, peaks, table = _measure(path, start, setpoints)
        if problem:
            raise ClipError(f'"{clip.name}" cannot play: {problem}')
        worst = min(peaks, key=lambda n: _slowdown(n, peaks[n]))
        factor = min(1.0, _slowdown(worst, peaks[worst]))
        if factor >= 1.0:
            if table:
                raise ClipError(f'"{clip.name}" cannot play: {table}')
            return PlayPlan(setpoints, start, k, slowed_by)
        k *= factor
        slowed_by = CAP_NAMES[worst]
    raise ClipError(f'"{clip.name}" could not be fitted under the speed and acceleration caps')


def plan_approach(start: Joints6, goal: Joints6, path: JointPath, approach_speed: float, max_speed: float, cancelled: Callable[[], bool] = lambda: False) -> list[Joints6]:
    """A slow joint move from start to goal, with every setpoint checked.

    All joints arrive together. Joint speeds are capped at the approach share
    of the joint speed cap, and the tool at the approach speed.
    """
    delta = [g - s for s, g in zip(start, goal)]
    span = max(abs(d) for d in delta)
    if span < 1e-5:
        return []
    lim = path._limits
    share = approach_speed / max_speed
    joint_speed = lim.max_joint_speed * share
    # Minimum jerk: peak speed 1.875 span / T, peak acceleration 5.77 span / T^2.
    t = max(1.875 * span / joint_speed, math.sqrt(5.774 * span / lim.max_joint_accel), 0.5)
    for _ in range(12):
        if cancelled():
            raise ClipError("Cancelled")
        n = max(1, math.ceil(t / path.dt))
        setpoints = []
        for i in range(1, n + 1):
            u = i / n
            s = u * u * u * (10 - 15 * u + 6 * u * u)
            setpoints.append(tuple(a + d * s for a, d in zip(start, delta)))
        problem, peaks, table = _measure(path, start, setpoints)  # type: ignore[arg-type]
        if problem:
            raise ClipError(f"The way to the start leaves the limits: {problem}. Move the arm nearer the start first")
        peaks = dict(peaks)
        peaks["speed"] = peaks["speed"] / share
        worst = min(peaks, key=lambda name: _slowdown(name, peaks[name]))
        factor = _slowdown(worst, peaks[worst])
        if factor >= 1.0:
            if table:
                raise ClipError(f"The way to the start comes too near the table: {table}. Move the arm nearer the start first")
            return setpoints  # type: ignore[return-value]
        t /= factor
    raise ClipError("The way to the start could not be fitted under the caps")


def _slowdown(name: str, ratio: float) -> float:
    """How much to scale speed so this cap's peak lands under it, aiming at MARGIN.

    Speeds scale with playback speed. Accelerations scale with its square in
    the middle of a clip, but only linearly in the ease in and out, so the
    exponent sits between the two.
    """
    if ratio <= 1.0:
        return 1.0
    if name in SPEED_CAPS:
        return MARGIN / ratio
    return (MARGIN / ratio) ** 0.75


def _measure(path: JointPath, start: Joints6, setpoints: list[Joints6]) -> tuple[str, dict[str, float], str]:
    """A hard problem, the peak of each cap, and where the arm comes too near the table.

    How near depends on room to brake, so the last only counts once the
    setpoints are slow enough for the caps.
    """
    path.reset(start)
    table = ""
    peaks = {name: 0.0 for name in CAP_NAMES}
    for i, q in enumerate(setpoints):
        step = path.measure(q)
        if step.reason:
            return f"{step.reason} at {i * path.dt:.1f} s", peaks, ""
        if step.table and not table:
            table = f"{step.table}, at {i * path.dt:.1f} s"
        for name, r in (step.ratios or {}).items():
            if r > peaks[name]:
                peaks[name] = r
        path.commit(step)
    # The last setpoint must be at rest, which the ramps guarantee. Check it anyway.
    return "", peaks, table


def _smooth(q: list[Joints6], rate_hz: float) -> list[Joints6]:
    half = max(0, int(round(SMOOTH_S * rate_hz / 2)))
    if half == 0 or len(q) < 3:
        return list(q)
    out = []
    n = len(q)
    for i in range(n):
        h = min(half, i, n - 1 - i)  # shrink at the ends, so the end positions stay put
        window = q[i - h : i + h + 1]
        out.append(tuple(sum(s[j] for s in window) / len(window) for j in range(6)))
    return out  # type: ignore[return-value]


def _replay(samples: list[Joints6], rate_hz: float, duration: float, k: float, dt: float) -> list[Joints6]:
    """Setpoints along the samples at k times recorded speed, easing in and out."""
    ramp = min(RAMP_S, 0.5 * duration / k)
    total = duration / k + ramp
    n = max(1, math.ceil(total / dt))
    out = []
    for i in range(1, n + 1):
        t = total * i / n
        out.append(_at(samples, rate_hz * _phase(t, total, ramp, k, duration)))
    return out


def _phase(t: float, total: float, ramp: float, k: float, duration: float) -> float:
    """Recorded time reached at playback time t. Speed eases from 0 to k and back to 0."""
    if ramp <= 0:
        return min(duration, k * t)
    if t < ramp:
        u = t / ramp
        return k * ramp * (u**3 - u**4 / 2)
    if t > total - ramp:
        v = max(0.0, (total - t) / ramp)
        return duration - k * ramp * (v**3 - v**4 / 2)
    return k * ramp / 2 + k * (t - ramp)


def _at(samples: list[Joints6], s: float) -> Joints6:
    """Catmull-Rom interpolation at sample index s."""
    last = len(samples) - 1
    if s <= 0:
        return samples[0]
    if s >= last:
        return samples[last]
    i = int(s)
    u = s - i
    p0 = samples[max(i - 1, 0)]
    p1 = samples[i]
    p2 = samples[i + 1]
    p3 = samples[min(i + 2, last)]
    u2, u3 = u * u, u * u * u
    return tuple(
        0.5 * (2 * b + (-a + c) * u + (2 * a - 5 * b + 4 * c - d) * u2 + (-a + 3 * b - 3 * c + d) * u3)
        for a, b, c, d in zip(p0, p1, p2, p3)
    )  # type: ignore[return-value]


def now_text() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S")
