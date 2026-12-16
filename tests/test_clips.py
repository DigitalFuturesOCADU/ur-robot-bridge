"""Clips and poses: files, checks, planning, recording and playback, with the fake driver."""

from __future__ import annotations

import json
import math
import time

import pytest

from ur_robot_bridge import kinematics
from ur_robot_bridge.clips import (
    Clip,
    ClipError,
    ClipStore,
    check_clip,
    check_name,
    from_json,
    plan_approach,
    plan_play,
    to_json,
    trim_still,
)
from ur_robot_bridge.limits import CAP_NAMES, JointPath, MotionRefused, Workspace
from ur_robot_bridge.messages import Message
from ur_robot_bridge.modes.clips import PlayState

from .conftest import make_config
from .test_bridge import make_bridge

TCP = (0.0, 0.0, 0.194, 0.0, 0.0, 0.0)
DOWN = (3.1416, 0.0, 0.0)


def joints_along(poses, seed):
    out = []
    q = seed
    for p in poses:
        q = kinematics.inverse_near(p, q, TCP)
        out.append(q)
    return out


def sweep_clip(name="sweep", seconds=2.0, dx=0.1, rate=125.0, seed=None, still=0.3, z=0.4):
    """A clip that rests, moves the tool dx along x and back smoothly, then rests."""
    from ur_robot_bridge.driver.fake import SEED_Q

    seed = seed or SEED_Q
    poses = []
    n_still = int(still * rate)
    n = int(seconds * rate)
    for i in range(n_still):
        poses.append((0.0, -0.65, z, *DOWN))
    for i in range(n + 1):
        u = i / n
        poses.append((dx * math.sin(math.pi * u) ** 2, -0.65, z, *DOWN))
    for i in range(n_still):
        poses.append((0.0, -0.65, z, *DOWN))
    q = joints_along(poses, seed)
    return Clip(name, "clip", rate, tuple(q), tuple(kinematics.forward(v, TCP) for v in q), TCP)


def joint_path(config):
    return JointPath(config, Workspace(config.limits.box_min, config.limits.box_max))


# Kinematics


def test_forward_and_inverse_agree():
    seed = (-1.3, -1.5, -1.8, -1.4, 1.57, -2.9)
    pose = (0.1, -0.7, 0.3, 3.0, 0.3, 0.1)
    q = kinematics.inverse_near(pose, seed, TCP)
    got = kinematics.forward(q, TCP)
    assert math.dist(got[:3], pose[:3]) < 1e-9


def test_fake_driver_joints_match_its_pose(driver):
    driver.connect()
    q = driver.joint_positions()
    assert math.dist(kinematics.forward(q, TCP)[:3], driver.tcp_pose()[:3]) < 1e-9


# Files and names


def test_clip_file_round_trip(tmp_path):
    clip = sweep_clip()
    store = ClipStore(tmp_path)
    store.save(clip, replace=False)
    back = store.load("sweep")
    assert back.kind == "clip" and len(back.q) == len(clip.q) and back.rate_hz == clip.rate_hz
    assert max(abs(a - b) for qa, qb in zip(back.q, clip.q) for a, b in zip(qa, qb)) < 1e-6
    listed = store.list()
    assert listed == [{"name": "sweep", "kind": "clip", "seconds": round(clip.seconds, 2), "end": listed[0]["end"]}]
    assert listed[0]["end"] == pytest.approx(list(clip.pose[-1]), abs=1e-4)


def test_saving_over_a_name_needs_replace(tmp_path):
    store = ClipStore(tmp_path)
    store.save(sweep_clip(), replace=False)
    with pytest.raises(ClipError, match="already a clip or pose"):
        store.save(sweep_clip(), replace=False)
    store.save(sweep_clip(), replace=True)


@pytest.mark.parametrize("bad", ["", "../etc", "a/b", "x" * 41, " ", "-lead", 5, None])
def test_names_that_are_not_plain_are_refused(bad):
    with pytest.raises(ClipError):
        check_name(bad)


def test_a_damaged_file_is_named(tmp_path):
    (tmp_path / "broken.json").write_text("{not json")
    store = ClipStore(tmp_path)
    with pytest.raises(ClipError, match='file for "broken" is damaged'):
        store.load("broken")
    assert store.list() == [{"name": "broken", "kind": "damaged", "seconds": 0.0}]


def test_unknown_clip_lists_the_saved_ones(tmp_path):
    store = ClipStore(tmp_path)
    store.save(sweep_clip("wave"), replace=False)
    with pytest.raises(ClipError, match='No clip or pose named "nod". Saved: wave.'):
        store.load("nod")


# Checks


def test_a_clip_inside_the_box_passes():
    check_clip(sweep_clip(), make_config())


def test_a_clip_that_leaves_the_box_is_refused_with_the_time():
    clip = sweep_clip(dx=0.5)  # x reaches 0.5, the box ends at 0.4
    with pytest.raises(ClipError, match=r"leaves the workspace box at \d+\.\d s"):
        check_clip(clip, make_config())


def test_a_clip_recorded_with_another_tcp_is_refused():
    clip = sweep_clip()
    other = Clip(clip.name, clip.kind, clip.rate_hz, clip.q, clip.pose, (0.0, 0.0, 0.15, 0.0, 0.0, 0.0))
    with pytest.raises(ClipError, match="different TCP"):
        check_clip(other, make_config())


def test_an_edited_clip_is_refused():
    clip = sweep_clip()
    data = json.loads(to_json(clip))
    data["q"][40][0] += 0.2  # the joints no longer match the recorded pose
    edited = from_json(json.dumps(data), "sweep")
    with pytest.raises(ClipError, match="does not match"):
        check_clip(edited, make_config())


def test_a_clip_longer_than_the_limit_is_refused():
    clip = sweep_clip(seconds=4.0)
    with pytest.raises(ClipError, match="over clips.max_seconds"):
        check_clip(clip, make_config(clips={"max_seconds": 2.0}))


def test_still_time_is_trimmed_to_a_quarter_second():
    clip = sweep_clip(still=1.0)
    q = list(clip.q)

    def moved(i, ref):
        return max(abs(a - b) for a, b in zip(q[i], ref)) > 0.002

    first = next(i for i in range(len(q)) if moved(i, q[0]))
    last = next(i for i in range(len(q) - 1, -1, -1) if moved(i, q[-1]))
    start, end = trim_still(q, clip.rate_hz)
    assert first - start == round(0.25 * 125)
    assert end - 1 - last == round(0.25 * 125)
    assert trim_still([q[0]] * 50, 125.0) == (0, 0)


# Planning


def test_every_planned_setpoint_is_under_the_caps():
    config = make_config()
    clip = sweep_clip(seconds=1.0, dx=0.2)  # fast: about 0.6 m/s peak
    plan = plan_play(clip, 1.0, joint_path(config))
    assert plan.speed < 1.0 and plan.slowed_by in CAP_NAMES.values()
    path = joint_path(config)
    path.reset(plan.start)
    for q in plan.setpoints:
        step = path.measure(q)
        assert not step.over(), step.over()
        path.commit(step)
    end = kinematics.forward(plan.setpoints[-1], TCP)
    assert math.dist(end[:3], (0.0, -0.65, 0.4)) < 1e-3


def test_a_slow_clip_plays_at_the_asked_speed():
    config = make_config()
    clip = sweep_clip(seconds=4.0, dx=0.05)
    plan = plan_play(clip, 0.5, joint_path(config))
    assert plan.speed == 0.5 and plan.slowed_by == ""
    played = len(plan.setpoints) * config.servo.dt
    assert played == pytest.approx(clip.seconds / 0.5 + 0.5, abs=0.02)  # plus the half second of easing


def test_approach_is_slow_and_ends_at_the_start():
    config = make_config()
    clip = sweep_clip()
    start = clip.q[0]
    here = (start[0] + 0.3, *start[1:])
    setpoints = plan_approach(here, start, joint_path(config), config.limits.approach_speed, config.limits.max_speed)
    assert setpoints[-1] == pytest.approx(start)
    path = joint_path(config)
    path.reset(here)
    for q in setpoints:
        step = path.measure(q)
        assert not step.over()
        assert step.velocity is not None and math.hypot(*step.velocity) <= config.limits.approach_speed * 1.001
        path.commit(step)


# Recording and playback through the bridge


def wait_ready(bridge, timeout=10.0):
    deadline = time.monotonic() + timeout
    while bridge.player.state is PlayState.PREPARING:
        assert time.monotonic() < deadline, "clip did not get ready"
        time.sleep(0.01)


def tick_until_idle(bridge, clock, limit_s=120.0):
    dt = bridge.config.servo.dt
    n = 0
    while bridge.player.active:
        bridge.tick()
        clock.t += dt
        n += 1
        assert n * dt < limit_s, "clip did not finish"
    return n


def record_by_hand(bridge, driver, clock, clip, name="wave"):
    """Record with freedrive while the fake arm is moved along the clip's joints."""
    bridge.record(name, freedrive=True)
    assert driver.freedrive_on
    dt = bridge.config.servo.dt
    for i in range(int(clip.seconds / dt) + 1):
        t = i * dt
        driver.set_joints(clip.q[min(int(round(t * clip.rate_hz)), len(clip.q) - 1)])
        bridge.tick()
        clock.t += dt


def test_record_by_hand_then_play_it_back():
    bridge, driver, clock = make_bridge()
    clip = sweep_clip(still=0.5)
    record_by_hand(bridge, driver, clock, clip)
    assert bridge.mode == "record"
    # Targets do nothing while the arm is in freedrive.
    assert bridge.handle(Message("/target", (32, -45, 60))) is None
    assert driver.setpoints == []
    text = bridge.save_recording()
    assert text.startswith('Saved "wave"') and not driver.freedrive_on
    saved = bridge.store.load("wave")
    assert 2.0 < saved.seconds < clip.seconds - 0.45  # still time trimmed to 0.25 s a side
    assert driver.calls.count("freedrive_on") == 1 and "freedrive_off" in driver.calls

    driver.set_joints(clip.q[0])
    reply = bridge.handle(Message("/clip/play", ("wave", 1.0)))
    assert reply.args[0] == 'Getting ready to play "wave"'
    assert bridge.mode == "clip"
    wait_ready(bridge)
    assert bridge.player.state in (PlayState.APPROACH, PlayState.PLAYING)
    bridge.handle(Message("/target", (32, -45, 60)))  # ignored while a clip plays
    tick_until_idle(bridge, clock)
    assert driver.setpoints == []  # joint motion only
    assert len(driver.joint_setpoints) > 100
    end = driver.tcp_pose()
    assert math.dist(end[:3], (0.0, -0.65, 0.4)) < 2e-3
    updates = [m.args[0] for m in bridge.status_updates()]
    assert 'Finished: "wave"' in updates
    assert bridge.mode == "idle" and not bridge.gate.latched


def test_a_clip_far_from_the_arm_starts_with_a_slow_approach():
    bridge, driver, clock = make_bridge()
    clip = sweep_clip("far")
    bridge.store.save(clip, replace=False)
    driver.move_by_hand((0.2, -0.75, 0.3, *DOWN))
    bridge.handle(Message("/clip/play", ("far",)))
    wait_ready(bridge)
    assert bridge.player.state is PlayState.APPROACH
    assert "Moving slowly to the start" in bridge.snapshot()["status_text"]
    tick_until_idle(bridge, clock)
    assert math.dist(driver.tcp_pose()[:3], (0.0, -0.65, 0.4)) < 2e-3


def test_clip_stop_holds_without_latching():
    bridge, driver, clock = make_bridge()
    bridge.store.save(sweep_clip("wave"), replace=False)
    bridge.handle(Message("/clip/play", ("wave",)))
    wait_ready(bridge)
    for _ in range(200):
        bridge.tick()
        clock.t += bridge.config.servo.dt
    sent = len(driver.joint_setpoints)
    assert bridge.handle(Message("/clip/stop", ())).args[0] == "Clip stopped"
    assert driver.calls[-1] == "servo_stop"
    for _ in range(50):
        bridge.tick()
    assert len(driver.joint_setpoints) == sent
    assert not bridge.gate.latched and bridge.mode == "idle"
    assert bridge.handle(Message("/clip/stop", ())).args[0] == "No clip is playing"


def test_stop_latches_and_ends_the_clip():
    bridge, driver, clock = make_bridge()
    bridge.store.save(sweep_clip("wave"), replace=False)
    bridge.handle(Message("/clip/play", ("wave",)))
    wait_ready(bridge)
    for _ in range(100):
        bridge.tick()
    bridge.handle(Message("/stop", ()))
    assert bridge.gate.latched and not bridge.player.active
    sent = len(driver.joint_setpoints)
    for _ in range(50):
        bridge.tick()
    assert len(driver.joint_setpoints) == sent
    reply = bridge.handle(Message("/clip/play", ("wave",)))
    assert reply.args[0].startswith("Error: Stopped")


def test_stop_while_recording_by_hand_ends_freedrive_first():
    bridge, driver, clock = make_bridge()
    bridge.record("wave", freedrive=True)
    bridge.stop("Stop button")
    assert not driver.freedrive_on
    assert driver.calls.index("freedrive_off") < len(driver.calls) - 1  # before servo_stop
    assert driver.calls[driver.calls.index("freedrive_off") + 1] == "servo_stop"
    assert not bridge.recorder.active
    assert "Recording discarded" in [m.args[0] for m in bridge.status_updates()]


def test_shutdown_ends_freedrive_before_disconnecting():
    bridge, driver, clock = make_bridge()
    bridge.record("wave", freedrive=True)
    bridge.shutdown()
    assert driver.calls.index("freedrive_off") < driver.calls.index("disconnect")


def test_a_recording_that_left_the_box_is_not_saved():
    bridge, driver, clock = make_bridge()
    clip = sweep_clip(dx=0.5)
    record_by_hand(bridge, driver, clock, clip, name="wide")
    assert bridge.snapshot()["clips"]["recording"]["left_box_at"] is not None
    with pytest.raises(ClipError, match="leaves the workspace box"):
        bridge.save_recording()
    assert not bridge.store.exists("wide")
    assert not driver.freedrive_on


def test_a_recording_where_nothing_moved_is_not_saved():
    bridge, driver, clock = make_bridge()
    bridge.record("still", freedrive=True)
    for _ in range(100):
        bridge.tick()
    with pytest.raises(ClipError, match="did not move"):
        bridge.save_recording()


def test_recording_stops_at_the_length_limit_and_ends_freedrive():
    bridge, driver, clock = make_bridge(clips={"max_seconds": 1.0})
    bridge.record("long", freedrive=True)
    for _ in range(400):
        bridge.tick()
    rec = bridge.snapshot()["clips"]["recording"]
    assert rec["full"] and rec["seconds"] == pytest.approx(1.0, abs=0.01)
    assert not driver.freedrive_on


def test_recording_from_targets_keeps_following():
    from .test_bridge import run

    bridge, driver, clock = make_bridge()
    bridge.record("drawn", freedrive=False)
    assert not driver.freedrive_on
    run(bridge, clock, 0.5, target=(0, -65, 40))
    run(bridge, clock, 2.0, target=(8, -65, 40))
    run(bridge, clock, 0.5)
    assert driver.setpoints, "follow mode still moved the arm"
    text = bridge.save_recording()
    assert text.startswith('Saved "drawn"')


def test_no_freedrive_while_following():
    from .test_bridge import run

    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    with pytest.raises(ClipError, match="following targets"):
        bridge.record("wave", freedrive=True)
    assert not driver.freedrive_on


def test_playing_while_following_hands_the_arm_over():
    from .test_bridge import run

    bridge, driver, clock = make_bridge()
    bridge.store.save(sweep_clip("wave"), replace=False)
    run(bridge, clock, 0.3, target=(0, -65, 40))
    assert bridge.mode == "follow"
    bridge.handle(Message("/clip/play", ("wave",)))
    assert bridge.mode == "clip"
    wait_ready(bridge)
    tick_until_idle(bridge, clock)
    assert not bridge.gate.latched and bridge.gate.stop_count == 0


def test_save_pose_and_move_to_it():
    bridge, driver, clock = make_bridge()
    driver.move_by_hand((0.1, -0.7, 0.3, *DOWN))
    assert bridge.save_pose("corner") == 'Saved pose "corner"'
    driver.move_by_hand((0.0, -0.65, 0.4, *DOWN))
    reply = bridge.handle(Message("/pose", ("corner",)))
    assert reply.args[0] == 'Getting ready to play "corner"'
    wait_ready(bridge)
    tick_until_idle(bridge, clock)
    assert math.dist(driver.tcp_pose()[:3], (0.1, -0.7, 0.3)) < 1e-4
    assert 'At pose: "corner"' in [m.args[0] for m in bridge.status_updates()]


def test_pose_message_refuses_a_clip():
    bridge, driver, clock = make_bridge()
    bridge.store.save(sweep_clip("wave"), replace=False)
    bridge.handle(Message("/pose", ("wave",)))
    deadline = time.monotonic() + 5
    while bridge.player.active and time.monotonic() < deadline:
        time.sleep(0.01)
    assert any("is a clip, not a pose" in m.args[0] for m in bridge.status_updates())
    assert driver.joint_setpoints == []


def test_a_clip_outside_the_box_is_refused_before_moving(tmp_path):
    bridge, driver, clock = make_bridge()
    wide = sweep_clip("wide", dx=0.5)
    (bridge.store.folder / "wide.json").write_text(to_json(wide))  # bypasses the check on save
    bridge.handle(Message("/clip/play", ("wide",)))
    deadline = time.monotonic() + 5
    while bridge.player.active and time.monotonic() < deadline:
        time.sleep(0.01)
    assert any("leaves the workspace box" in m.args[0] for m in bridge.status_updates())
    assert driver.joint_setpoints == []


def test_the_gate_refuses_a_joint_jump():
    bridge, driver, clock = make_bridge()
    q = bridge.gate.begin_joints()
    jump = (q[0] + 0.1, *q[1:])
    with pytest.raises(MotionRefused, match="joint speed cap"):
        bridge.gate.servo_joints(jump)
    assert bridge.gate.latched and driver.joint_setpoints == []


def test_the_gate_refuses_joints_that_put_the_tool_outside_the_box():
    bridge, driver, clock = make_bridge()
    bridge.gate.begin_joints()
    outside = kinematics.inverse_near((0.0, -0.65, 0.7, *DOWN), driver.joint_positions(), TCP)
    with pytest.raises(MotionRefused, match="outside the workspace box"):
        bridge.gate.servo_joints(outside)
    assert driver.joint_setpoints == []


def test_joint_motion_needs_a_matching_arm_model():
    bridge, driver, clock = make_bridge()
    driver._q = tuple(v + 0.05 for v in driver.joint_positions())  # joints that disagree with the pose
    driver._q_stale = False
    with pytest.raises(MotionRefused, match="UR10e model"):
        bridge.gate.begin_joints()


def test_status_has_the_planned_tool_path_while_a_clip_plays():
    bridge, driver, clock = make_bridge()
    bridge.store.save(sweep_clip("wave"), replace=False)
    bridge.handle(Message("/clip/play", ("wave",)))
    wait_ready(bridge)
    path = bridge.snapshot()["clips"]["playing"]["path"]
    assert 10 < len(path) <= 302
    assert max(p[0] for p in path) == pytest.approx(0.1, abs=2e-3)  # the sweep's far end
    tick_until_idle(bridge, clock)
    assert bridge.snapshot()["clips"]["playing"] is None


def test_saving_a_pose_tilted_past_the_target_limits_warns():
    import math

    from ur_robot_bridge.rotation import quat_from_rotvec, rotvec_from_quat, tool_orientation

    bridge, driver, clock = make_bridge()
    assert "past the /target limits" not in bridge.save_pose("level")
    base = quat_from_rotvec(bridge.config.tool.orientation)
    tilted = rotvec_from_quat(tool_orientation(base, 0.0, math.radians(45), 0.0))
    driver.move_by_hand((*driver.tcp_pose()[:3], *tilted))
    text = bridge.save_pose("leaning")
    assert "tilt 45°" in text and "past the /target limits" in text
