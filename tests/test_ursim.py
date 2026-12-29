"""Integration tests against URSim in Docker.

    uv run python scripts/ursim.py up
    uv run python scripts/ursim.py home
    uv run pytest -m ursim

These move the simulated arm. They talk to 127.0.0.1 only and skip when URSim
is not running with brakes released.
"""

from __future__ import annotations

import asyncio
import math
import socket
import time

import aiohttp
import pytest

from ur_robot_bridge import kinematics
from ur_robot_bridge.bridge import Bridge
from ur_robot_bridge.clearance import TABLE_CLEARANCE
from ur_robot_bridge.driver.ur import URDriver
from ur_robot_bridge.messages import Message
from ur_robot_bridge.phones import PhoneSettings
from ur_robot_bridge.servers import Servers

from .test_room import Phone, StandInServer, until
from .test_servers import make_config_with_free_ports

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
    """Send a target given in metres, as the message's centimetres."""
    b.handle(Message("/target", [x * 100, y * 100, z * 100]))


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
    want = (min(bridge.gate.workspace.max[0], start[0] + 0.04), start[1], start[2])  # 4 cm along x
    _hold(bridge, want, 4.0)
    got = _pose(bridge)[:3]
    assert math.dist(want, got) < 0.003
    assert bridge.mode == "follow"
    assert not bridge.gate.latched


def test_stop_halts_motion_and_latches(bridge):
    start = _pose(bridge)[:3]
    _hold(bridge, start, 0.5)
    far = (max(bridge.gate.workspace.min[0], start[0] - 0.04), start[1], start[2])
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
    _hold(bridge, start, 0.5)
    time.sleep(config.limits.watchdog_ms / 1000 + 0.5)
    assert bridge.mode == "paused"
    assert "No targets" in bridge.gate.last_stop_reason
    assert not bridge.gate.latched


def test_stop_while_moving_fast_leaves_no_protective_stop(bridge):
    # Regression: a robot-side watchdog shorter than the stop tripped a
    # protective stop (C207A0) whenever Stop was pressed at speed.
    start = _pose(bridge)[:3]
    _hold(bridge, start, 0.3)
    w = bridge.gate.workspace
    t0 = time.monotonic()
    while (el := time.monotonic() - t0) < 1.5:  # targets moving at 20 cm/s along x
        _target(bridge, max(w.min[0], start[0] - 0.2 * el), start[1], start[2])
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
    start = _pose(bridge)[:3]
    _hold(bridge, start, 0.5)
    bridge.record("ursim-arc", freedrive=False, replace=True)
    t0 = time.monotonic()
    while (el := time.monotonic() - t0) < 3.0:  # an arc of about 6 cm at 4 cm/s
        a = math.pi * el / 3.0
        _target(bridge, start[0] + 0.06 * math.sin(a), start[1] + 0.03 * (1 - math.cos(a)), start[2])
        time.sleep(1 / 60)
    end_target = (start[0], start[1] + 0.06, start[2])
    _hold(bridge, end_target, 1.0)
    text = bridge.save_recording()
    assert text.startswith('Saved "ursim-arc"')
    clip = bridge.store.load("ursim-arc")
    assert clip.seconds > 2.5

    # Move away, let follow mode time out, then play the clip from there.
    _hold(bridge, (start[0] - 0.04, start[1] - 0.025, start[2] + 0.025), 3.0)
    time.sleep(0.6)
    assert bridge.mode == "paused"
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
    _hold(bridge, _pose(bridge)[:3], 1.0)
    assert bridge.mode == "follow"


def test_save_a_pose_and_go_back_to_it(bridge):
    here = _pose(bridge)
    bridge.save_pose("ursim-pose", replace=True)
    _hold(bridge, (here[0] + 0.048, here[1], here[2] - 0.03), 3.0)
    time.sleep(0.6)
    assert math.dist(_pose(bridge)[:3], here[:3]) > 0.02
    reply = bridge.handle(Message("/pose", ["ursim-pose"]))
    assert reply.args[0] == 'Getting ready to play "ursim-pose"'
    _wait_clip(bridge)
    time.sleep(0.3)
    assert math.dist(_pose(bridge)[:3], here[:3]) < 0.002
    _no_protective_stop(bridge)


def test_one_move_goes_there_with_no_more_messages(bridge):
    """/move: one message, then nothing. The arm arrives and holds, no pause."""
    here = _pose(bridge)[:3]
    box = bridge.gate.workspace
    goal = (max(box.min[0], here[0] - 0.08), here[1], min(box.max[2], here[2] + 0.03))
    reply = bridge.handle(Message("/move", [v * 100 for v in goal]))
    assert reply.args[0].startswith("Moving to")
    end = time.monotonic() + 15
    while bridge.mode == "move" and time.monotonic() < end:
        time.sleep(0.05)
    assert bridge.mode == "idle"
    time.sleep(0.5)
    assert math.dist(_pose(bridge)[:3], goal) < 0.002
    assert bridge.gate.stop_count == 0  # never paused or stopped
    _no_protective_stop(bridge)


def test_joint_check_tracks_the_robot_joints(bridge):
    """The gate's model joints for servoL setpoints stay with the robot's own
    inverse kinematics, and an out-of-reach move is refused before it starts."""
    here = _pose(bridge)[:3]
    box = bridge.gate.workspace
    goal = (min(box.max[0], here[0] + 0.08), here[1], max(box.min[2], here[2] - 0.05))
    assert bridge.handle(Message("/move", [v * 100 for v in goal])).args[0].startswith("Moving to")
    worst = 0.0
    end = time.monotonic() + 15
    while bridge.mode == "move" and time.monotonic() < end:
        with bridge._lock:
            model = bridge.gate._servo_q
            actual = bridge.gate.actual_joints()
        if model is not None:
            # The robot lags its setpoint a little while moving.
            worst = max(worst, max(abs(a - b) for a, b in zip(model, actual)))
        time.sleep(0.02)
    assert bridge.mode == "idle"
    assert math.degrees(worst) < 3.0, f"model joints {math.degrees(worst):.1f}° from the robot's"

    reply = bridge.handle(Message("/move", [-40, -90, 65, 0, 30, 0]))
    assert reply.args[0].startswith("Cannot move: Out of reach"), reply.args
    assert bridge.gate.stop_count == 0
    _no_protective_stop(bridge)


def _wait(cond, seconds: float) -> bool:
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.05)
    return False


def test_pendant_taking_control_stops_the_bridge_and_resume_takes_it_back(bridge):
    """Jogging on the pendant ends the bridge's control script. Stopping it from
    the dashboard does the same, and can be done from a test."""
    assert _dashboard("stop").startswith("Stopped")
    assert _wait(lambda: bridge.mode == "stopped", 3.0), bridge.mode
    assert "pendant took control" in bridge.gate.latch_reason
    assert bridge.handle(Message("/resume")).args[0].startswith("Cannot resume")

    here = _pose(bridge)
    assert bridge.resume().args[0] == "Resumed"
    time.sleep(0.5)
    assert math.dist(_pose(bridge)[:3], here[:3]) < 1e-4  # taking control back does not move the arm
    goal = (here[0] + 0.05 if here[0] < 0 else here[0] - 0.05, here[1], here[2])
    assert bridge.handle(Message("/move", [v * 100 for v in goal])).args[0].startswith("Moving to")
    assert _wait(lambda: bridge.mode == "idle", 15.0)
    assert math.dist(_pose(bridge)[:3], goal) < 0.001
    _no_protective_stop(bridge)


def test_speed_slider_does_not_slow_servo_moves_and_moves_still_arrive(bridge):
    """The pendant's speed slider leaves servoL at full speed in URSim, but the
    robot trails further behind. A /move holds its last setpoint until it is there."""
    import rtde_io

    io = rtde_io.RTDEIOInterface(HOST)
    try:
        io.setSpeedSlider(0.5)
        time.sleep(0.5)
        assert bridge.snapshot()["robot"]["speed_fraction"] == 0.5
        here = _pose(bridge)[:3]
        goal = (here[0] + 0.12 if here[0] < 0 else here[0] - 0.12, here[1], here[2])
        start = time.monotonic()
        assert bridge.handle(Message("/move", [*(v * 100 for v in goal), 0, 1])).args[0].startswith("Moving to")
        assert _wait(lambda: bridge.mode == "idle", 15.0)
        took = time.monotonic() - start
        arrived = [m.args[0] for m in bridge.status_updates() if m.args[0].startswith("Arrived")]
        assert arrived and "short" not in arrived[-1], arrived
        assert math.dist(_pose(bridge)[:3], goal) < 0.001
        assert took < 3.0  # 12 cm at 25 cm/s, not slowed to half speed
    finally:
        io.setSpeedSlider(1.0)
        time.sleep(0.3)
        io.disconnect()
    _no_protective_stop(bridge)


def test_tool_angles_on_ursim(bridge):
    """Turn and tilt from /target reach the robot within the caps."""
    from ur_robot_bridge.rotation import quat_from_rotvec, tool_angles

    end = time.monotonic() + 12
    while time.monotonic() < end:
        bridge.handle(Message("/target", [0, -65, 40, 45, 15, -10]))
        time.sleep(1 / 30)
    base = quat_from_rotvec(bridge.config.tool.orientation)
    got = tool_angles(base, quat_from_rotvec(tuple(_pose(bridge)[3:])))
    assert [math.degrees(a) for a in got] == pytest.approx([45, 15, -10], abs=0.5)
    _no_protective_stop(bridge)


def _look_sweep(b: Bridge, path, seconds: float, watch=None) -> None:
    """Send path(t) as /look at 30 a second, as a sketch would."""
    start = time.monotonic()
    while (t := time.monotonic() - start) < seconds:
        b.handle(Message("/look", path(t)))
        if watch:
            watch()
        assert not b.gate.latched, b.gate.latch_reason
        time.sleep(1 / 30)


def test_look_points_the_tool_at_the_look_point(bridge):
    from ur_robot_bridge.look import LookSetting, looks_at
    from ur_robot_bridge.rotation import quat_from_rotvec

    _look_sweep(bridge, lambda t: [5, -70, 6, 30], 14.0)
    pose = _pose(bridge)
    off = looks_at(tuple(pose[:3]), quat_from_rotvec(tuple(pose[3:])), LookSetting(), (0.05, -0.7, 0.06))
    assert math.degrees(off) < 1.0
    assert math.dist(pose[:3], (0.05, -0.7, 0.06)) == pytest.approx(0.30, abs=0.01)
    assert bridge.snapshot()["status_text"].startswith("Looking")
    _no_protective_stop(bridge)


def test_looking_round_at_people_keeps_the_wrist_moving_smoothly(bridge):
    """Looking sideways at heads would point the flange along the shoulder's
    axis, where wrist 2 is at 0. The aim keeps off it, so nothing stops."""
    lowest = [1.0]

    def watch():
        with bridge._lock:
            q = bridge.gate.actual_joints()
        lowest[0] = min(lowest[0], abs(math.sin(q[4])))

    def heads(t):
        return [150 * math.sin(t / 4), -120 * abs(math.cos(t / 4)) - 30, 140, 60]

    _look_sweep(bridge, heads, 22.0, watch)
    assert math.degrees(math.asin(lowest[0])) > 15
    _no_protective_stop(bridge)


def test_a_held_object_stays_in_the_box_on_ursim(bridge):
    from ur_robot_bridge.rotation import quat_from_rotvec, rotate

    assert bridge.handle(Message("/look/axis", ["+z", 15])).args[0] == "Look axis +z, object 15 cm"
    lowest = [1.0]

    def watch():
        pose = _pose(bridge)
        end = rotate(quat_from_rotvec(tuple(pose[3:])), (0.0, 0.0, 0.15))
        lowest[0] = min(lowest[0], pose[2] + end[2])

    _look_sweep(bridge, lambda t: [30 * math.sin(t / 3), -70 + 15 * math.cos(t / 4), 6, 25], 16.0, watch)
    # The robot trails its setpoints by a little, so allow a few millimetres.
    assert lowest[0] > bridge.config.limits.box_min[2] - 0.004
    _no_protective_stop(bridge)


def test_a_smaller_working_area_holds_the_robot_in(bridge):
    here = _pose(bridge)[:3]
    lo = (here[0] - 0.1, here[1] - 0.1, here[2] - 0.1)
    hi = (here[0] + 0.05, here[1] + 0.1, here[2] + 0.1)
    corners = [v * 100 for v in (*lo, *hi)]
    reply = bridge.handle(Message("/workspace/set", corners))
    assert reply.address == "/workspace", reply.args
    farthest = [-1.0]

    def watch():
        farthest[0] = max(farthest[0], _pose(bridge)[0] - hi[0])

    end = time.monotonic() + 8
    while time.monotonic() < end:
        _target(bridge, here[0] + 0.3, here[1], here[2])  # 30 cm along x, past the area
        watch()
        time.sleep(1 / 60)
    assert _pose(bridge)[0] == pytest.approx(hi[0], abs=0.003)
    assert farthest[0] < 0.003  # the robot trails its setpoints by a little
    assert not bridge.gate.latched
    _no_protective_stop(bridge)


def test_a_look_that_puts_a_wrist_at_the_table_is_refused(bridge):
    """The tool would lie flat at the box floor, with the tip in the box and a
    wrist at the table. From some poses the arm can start toward it, and is
    refused on the way, so this watches the clearance throughout."""
    lowest, results = 9.0, []
    end = time.monotonic() + 10.0
    while time.monotonic() < end:
        bridge.handle(Message("/look", [110, -60, 6, 20]))
        results.append(bridge.snapshot()["recent"][0]["result"])
        lowest = min(lowest, bridge.gate.table.lowest(_joints(bridge)).height)
        time.sleep(1 / 30)
    assert any("table top" in r for r in results[-30:]), results[-1]
    assert lowest > TABLE_CLEARANCE
    before = _joints(bridge)
    time.sleep(0.5)
    assert max(abs(a - b) for a, b in zip(_joints(bridge), before)) < 1e-3
    assert not bridge.gate.latched


def test_the_robot_makes_the_motion_the_preview_showed(bridge):
    """The simulated arm follows the previewed joint positions, and ends where the preview does."""
    here = _pose(bridge)[:3]
    bridge.save_pose("ursim-preview", replace=True)
    _hold(bridge, (here[0] + 0.04, here[1], here[2] - 0.02), 3.0)
    time.sleep(0.6)
    before = _joints(bridge)
    plan = bridge.preview("ursim-preview")
    assert plan["seconds"] > 0.5
    time.sleep(0.3)
    assert max(abs(a - b) for a, b in zip(_joints(bridge), before)) < 1e-3  # looking moved nothing
    bridge.handle(Message("/pose", ["ursim-preview"]))
    path = [f["arm"][-1] for f in plan["frames"]]
    for q in _wait_clip(bridge):
        tip = kinematics.position(q, bridge.config.tool.tcp_offset)
        assert min(math.dist(tip, p) for p in path) < 0.004
    assert math.dist(_pose(bridge)[:3], path[-1]) < 0.002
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


def test_a_phone_drives_ursim_through_a_room_and_the_arm_stops_when_it_leaves():
    async def go():
        config = make_config_with_free_ports()
        bridge = Bridge(config, URDriver(HOST))
        assert bridge.robot_kind == "sim"
        async with StandInServer() as server, aiohttp.ClientSession() as session:
            servers = Servers(bridge, config, phones=PhoneSettings(server.url))
            await asyncio.to_thread(bridge.start)
            await servers.start()
            try:
                await servers.phones.open()
                room = servers.phones.room
                await until(lambda: room.connected)
                assert server.robot["kind"] == "sim"
                ana = await Phone(session, room._url(), "Ana").join()
                x, y, z = (v * 100 for v in _pose(bridge)[:3])
                goal = x + (4 if x < 0 else -4)
                await ana.hold([goal, y, z], 4.0)
                assert _pose(bridge)[0] * 100 == pytest.approx(goal, abs=0.5)
                await ana.send("/move", x, y, z)  # goes on without a stream
                await until(lambda: bridge.mode == "move")
                await ana.leave()
                await until(lambda: bridge.mode == "paused")
                await asyncio.sleep(0.5)
                still = _pose(bridge)[:3]
                await asyncio.sleep(0.5)
                assert math.dist(still, _pose(bridge)[:3]) < 1e-4
                assert not bridge.gate.latched
            finally:
                await servers.stop()
                await asyncio.to_thread(bridge.shutdown)

    asyncio.run(go())
