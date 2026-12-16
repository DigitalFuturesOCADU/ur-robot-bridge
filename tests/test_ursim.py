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


# Clips


def _joints(b: Bridge):
    with b._lock:
        return b.gate.actual_joints()


def _wait_clip(b: Bridge, timeout: float = 90.0) -> list:
    """Wait for the clip to finish, sampling the joints along the way."""
    seen = []
    end = time.monotonic() + timeout
    while b.player.active:
        assert time.monotonic() < end, "clip did not finish"
        seen.append(_joints(b))
        time.sleep(0.02)
    return seen


def _no_protective_stop(b: Bridge):
    with b._lock:
        state = b.gate._driver.state()
    assert state.connected and not state.protective_stop and not state.emergency_stop, state


def test_record_from_targets_then_play_it_back(bridge):
    w = bridge.gate.workspace
    start = w.to_normalized(_pose(bridge)[:3])
    _hold(bridge, start, 0.5)
    bridge.record("ursim-arc", freedrive=False, replace=True)
    t0 = time.monotonic()
    while (el := time.monotonic() - t0) < 3.0:  # an arc of about 60 mm at 0.04 m/s
        a = math.pi * el / 3.0
        _target(bridge, start[0] + 0.06 * math.sin(a) / (w.max[0] - w.min[0]),
                start[1] + 0.03 * (1 - math.cos(a)) / (w.max[1] - w.min[1]), start[2])
        time.sleep(1 / 60)
    end_target = (start[0], start[1] + 0.06 / (w.max[1] - w.min[1]), start[2])
    _hold(bridge, end_target, 1.0)
    text = bridge.save_recording()
    assert text.startswith('Saved "ursim-arc"')
    clip = bridge.store.load("ursim-arc")
    assert clip.seconds > 2.5

    # Move away, let follow mode time out, then play the clip from there.
    _hold(bridge, (start[0] - 0.05, start[1] - 0.05, start[2] + 0.05), 3.0)
    time.sleep(0.6)
    assert bridge.mode == "idle"
    bridge.status_updates()
    reply = bridge.handle(Message("/clip/play", ["ursim-arc", 1.0]))
    assert reply.args[0] == 'Getting ready to play "ursim-arc"'
    seen = _wait_clip(bridge)
    updates = [m.args[0] for m in bridge.status_updates()]
    assert 'Finished: "ursim-arc"' in updates, updates
    _no_protective_stop(bridge)
    assert not bridge.gate.latched
    # The arm ends where the recording ended, with the same joint positions.
    time.sleep(0.3)
    q = _joints(bridge)
    assert max(abs(a - b) for a, b in zip(q, clip.q[-1])) < 0.003
    assert math.dist(_pose(bridge)[:3], clip.pose[-1][:3]) < 0.003
    assert len(seen) > 50


def test_freedrive_recording_starts_and_ends_cleanly(bridge):
    bridge.record("ursim-hand", freedrive=True, replace=True)
    assert bridge.gate.freedrive_on and bridge.mode == "record"
    time.sleep(1.0)  # URSim cannot be pushed, so nothing moves
    assert bridge.discard_recording() == "Recording discarded"
    assert not bridge.gate.freedrive_on
    _no_protective_stop(bridge)
    # The arm can still be driven after freedrive.
    start = bridge.gate.workspace.to_normalized(_pose(bridge)[:3])
    _hold(bridge, start, 1.0)
    assert bridge.mode == "follow"


def test_save_a_pose_and_go_back_to_it(bridge):
    here = _pose(bridge)
    bridge.save_pose("ursim-pose", replace=True)
    start = bridge.gate.workspace.to_normalized(here[:3])
    _hold(bridge, (start[0] + 0.06, start[1], start[2] - 0.06), 3.0)
    time.sleep(0.6)
    assert math.dist(_pose(bridge)[:3], here[:3]) > 0.02
    reply = bridge.handle(Message("/pose", ["ursim-pose"]))
    assert reply.args[0] == 'Getting ready to play "ursim-pose"'
    _wait_clip(bridge)
    time.sleep(0.3)
    assert math.dist(_pose(bridge)[:3], here[:3]) < 0.002
    _no_protective_stop(bridge)


def test_tool_angles_on_ursim(bridge):
    """Turn and tilt from /target reach the robot within the caps."""
    from ur_robot_bridge.rotation import quat_from_rotvec, tool_angles

    end = time.monotonic() + 12
    while time.monotonic() < end:
        bridge.handle(Message("/target", [0.5, 0.5, 0.5, 45, 15, -10]))
        time.sleep(1 / 30)
    base = quat_from_rotvec(bridge.config.tool.orientation)
    got = tool_angles(base, quat_from_rotvec(tuple(_pose(bridge)[3:])))
    assert [math.degrees(a) for a in got] == pytest.approx([45, 15, -10], abs=0.5)
    _no_protective_stop(bridge)


def test_gripper_urcap_answers_without_a_gripper(config):
    """URSim runs the Robotiq URCap, but has no gripper to drive. The bridge
    connects, reports that, and sends no moves. Moves need a hardware check."""
    from ur_robot_bridge.gripper import MODELS, RobotiqGripper

    g = RobotiqGripper(HOST, MODELS[config.gripper.model])
    b = Bridge(config, URDriver(HOST), gripper=g)
    b.start()
    try:
        end = time.monotonic() + 5
        while time.monotonic() < end and not g.state().connected:
            time.sleep(0.05)
        time.sleep(0.3)
        s = b.snapshot()["gripper"]
        assert s["connected"] and not s["found"]
        reply = b.handle(Message("/gripper/close", []))
        assert reply.args[0].startswith("Gripper not ready: No gripper answers")
    finally:
        b.shutdown()
