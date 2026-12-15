"""Find and control a bridge that is already running on this laptop.

Used for the one-bridge-per-laptop check at startup, and for the `--status`
and `--stop` command-line options. Talks to 127.0.0.1 only.
"""

from __future__ import annotations

import json
import socket
import time
import urllib.error
import urllib.request
from typing import Any

from .servers import CONTROL_HEADER

TIMEOUT = 2.0


def _url(port: int, path: str) -> str:
    return f"http://127.0.0.1:{port}{path}"


def running_status(port: int) -> dict[str, Any] | None:
    """The running bridge's /status, or None if no bridge answers on this port."""
    try:
        with urllib.request.urlopen(_url(port, "/status"), timeout=TIMEOUT) as r:
            data = json.loads(r.read())
    except (OSError, ValueError):
        return None
    if isinstance(data, dict) and "robot" in data and "mode" in data:
        return data
    return None


def request_shutdown(port: int, wait: float = 15.0) -> bool:
    """Ask the bridge on this port to stop the arm and quit. True once it has gone."""
    req = urllib.request.Request(_url(port, "/api/shutdown"), data=b"{}", method="POST", headers={CONTROL_HEADER: "1"})
    try:
        with urllib.request.urlopen(req, timeout=TIMEOUT):
            pass
    except urllib.error.HTTPError:
        return False
    except OSError:
        return not port_in_use_tcp("127.0.0.1", port)
    deadline = time.monotonic() + wait  # the port closes after motion has stopped
    while time.monotonic() < deadline:
        if not port_in_use_tcp("127.0.0.1", port):
            return True
        time.sleep(0.25)
    return False


def port_in_use_tcp(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def port_in_use_udp(host: str, port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.bind((host, port))
        except OSError:
            return True
    return False


def describe(status: dict[str, Any]) -> str:
    """A few lines about a running bridge, for `--status`."""
    robot = status["robot"]
    where = "fake robot" if robot.get("fake") else f"{'URSim' if robot['target'] == 'sim' else 'robot'} at {robot['address']}"
    lines = [
        f"Bridge running for {robot['name']} ({where})",
        f"Status: {status.get('status_text', status['mode'])}",
        f"Robot: {'connected' if robot['connected'] else 'not connected'}, mode {robot['robot_mode']}, safety {robot['safety_status']}",
    ]
    if status.get("position"):
        x, y, z = status["position"]
        lines.append(f"Tool at x {round(x * 1000)} mm, y {round(y * 1000)} mm, z {round(z * 1000)} mm")
    t = status["targets"]
    lines.append(f"Targets: {t['accepted']} accepted, {t['clamped']} clamped, {t['rejected']} rejected")
    return "\n".join(lines)
