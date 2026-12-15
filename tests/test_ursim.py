"""Integration tests against URSim in Docker.

    uv run python scripts/ursim.py up
    uv run python scripts/ursim.py home
    uv run pytest -m ursim

These move the simulated arm. They talk to 127.0.0.1 only and skip when URSim
is not running with brakes released.
"""

from __future__ import annotations

import math
import socket
import time

import pytest

from ur_robot_bridge.bridge import Bridge
from ur_robot_bridge.driver.ur import URDriver
from ur_robot_bridge.messages import Message

pytestmark = pytest.mark.ursim

HOST = "127.0.0.1"


def _dashboard(command: str) -> str:
    with socket.create_connection((HOST, 29999), timeout=2.0) as s:
        f = s.makefile("rw", encoding="utf-8", newline="\n")
        f.readline()
        f.write(command + "\n")
        f.flush()
        return f.readline().strip()


@pytest.fixture(scope="module", autouse=True)
def ursim_running():
    try:
        mode = _dashboard("robotmode")
    except OSError:
        pytest.skip("URSim is not running. Start it with scripts/ursim.py up")
    if not mode.endswith("RUNNING"):
        pytest.skip(f"URSim is not ready ({mode}). Run scripts/ursim.py up")


@pytest.fixture
def bridge(config):
    b = Bridge(config, URDriver(HOST))
    b.start()
    pose = _pose(b)
    if not b.gate.workspace.contains(pose[:3], tol=1e-3):
        b.shutdown()
        pytest.skip("URSim's tool is outside the workspace box. Run scripts/ursim.py home")
    yield b
    b.shutdown()
    assert b.gate._driver._control is None  # disconnected after stopping


def _pose(b: Bridge):
    # ur_rtde is not thread-safe, so read the robot under the bridge's lock,
    # as the bridge itself does.
    with b._lock:
        return b.gate._driver.tcp_pose()


def _target(b: Bridge, x: float, y: float, z: float) -> None:
    b.handle(Message("/target", [x, y, z]))


def _hold(b: Bridge, xyz, seconds: float) -> None:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        _target(b, *xyz)
        time.sleep(1 / 60)


def test_tcp_matches_config(bridge, config):
    with bridge._lock:
        offset = bridge.gate._driver.tcp_offset()
    assert offset == pytest.approx(config.tool.tcp_offset, abs=1e-4)


def test_follows_a_target_and_settles_there(bridge):
    start = _pose(bridge)[:3]
    norm = bridge.gate.workspace.to_normalized(start)
    goal = (min(1.0, norm[0] + 0.05), norm[1], norm[2])  # 40 mm along x
    _hold(bridge, goal, 4.0)
    want = bridge.gate.workspace.from_normalized(goal)
    got = _pose(bridge)[:3]
    assert math.dist(want, got) < 0.003
    assert bridge.mode == "follow"
    assert not bridge.gate.latched


def test_stop_halts_motion_and_latches(bridge):
    start = _pose(bridge)[:3]
    norm = bridge.gate.workspace.to_normalized(start)
    _hold(bridge, norm, 0.5)
    far = (max(0.0, norm[0] - 0.05), norm[1], norm[2])
    _hold(bridge, far, 0.15)
    bridge.stop("Test stop")
    time.sleep(1.0)
    p1 = _pose(bridge)[:3]
    _hold(bridge, far, 0.5)  # ignored while latched
    p2 = _pose(bridge)[:3]
    assert math.dist(p1, p2) < 1e-4
    assert bridge.gate.latched
    bridge.resume()
    assert not bridge.gate.latched


def test_no_targets_pauses_the_arm(bridge, config):
    start = _pose(bridge)[:3]
    norm = bridge.gate.workspace.to_normalized(start)
    _hold(bridge, norm, 0.5)
    time.sleep(config.limits.watchdog_ms / 1000 + 0.5)
    assert bridge.mode == "idle"
    assert "No targets" in bridge.gate.last_stop_reason
    assert not bridge.gate.latched


def test_stop_while_moving_fast_leaves_no_protective_stop(bridge):
    # Regression: a robot-side watchdog shorter than the stop tripped a
    # protective stop (C207A0) whenever Stop was pressed at speed.
    start = bridge.gate.workspace.to_normalized(_pose(bridge)[:3])
    _hold(bridge, start, 0.3)
    w = bridge.gate.workspace
    x_span = w.max[0] - w.min[0]
    t0 = time.monotonic()
    while (el := time.monotonic() - t0) < 1.5:  # targets moving at 0.2 m/s along x
        nx = start[0] - 0.2 * el / x_span
        _target(bridge, max(0.0, nx), start[1], start[2])
        time.sleep(1 / 60)
    bridge.stop("Test stop at speed")
    time.sleep(2.0)
    with bridge._lock:
        state = bridge.gate._driver.state()
    assert state.connected and not state.protective_stop, state
    assert bridge.resume().args[0] == "Resumed"
