"""The bridge core, driven through messages with a simulated clock."""

import pytest

from ur_robot_bridge.bridge import Bridge
from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.gripper import MODELS, FakeGripper
from ur_robot_bridge.messages import Message
from ur_robot_bridge.vec import dist

from .conftest import make_config


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def make_bridge(**sections):
    config = make_config(**sections)
    driver = FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))
    clock = Clock()
    gripper = FakeGripper(MODELS[config.gripper.model], clock) if config.gripper.enabled else None
    bridge = Bridge(config, driver, clock=clock, gripper=gripper)
    bridge.start(run_loop=False)
    return bridge, driver, clock


def run(bridge, clock, seconds, target=None, every=1 / 60):
    dt = bridge.config.servo.dt
    next_send = clock.t
    end = clock.t + seconds
    while clock.t < end:
        if target is not None and clock.t >= next_send:
            assert bridge.handle(Message("/target", target)) is None
            next_send += every
        bridge.tick()
        clock.t += dt


def test_target_message_moves_the_arm_inside_the_box():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 2.0, target=(4, -65, 40))
    # 0.55 of the way across an x range of -0.4 to 0.4 is 0.04 m.
    assert dist(driver.tcp_pose()[:3], (0.04, -0.65, 0.4)) < 1e-4
    box = bridge.gate.workspace
    assert all(box.contains(p[:3], tol=1e-9) for p in driver.setpoints)


def test_out_of_range_target_is_clamped():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.5, target=(0, -65, 40))
    run(bridge, clock, 6.0, target=(0, -65, -135))
    assert bridge.snapshot()["targets"]["clamped"] > 0
    assert min(p[2] for p in driver.setpoints) >= 0.15 - 1e-9


def test_bad_message_gets_an_error_reply_and_no_motion():
    bridge, driver, clock = make_bridge()
    reply = bridge.handle(Message("/target", ("left", 0, 0)))
    assert reply.address == "/status"
    assert reply.args[0].startswith("Error:")
    run(bridge, clock, 0.5)
    assert driver.setpoints == []
    assert bridge.snapshot()["messages"]["errors"] == 1


def test_stop_and_resume_messages():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.5, target=(0, -65, 40))
    reply = bridge.handle(Message("/stop"))
    assert "resume" in reply.args[0]
    assert bridge.mode == "stopped"
    n = len(driver.setpoints)
    run(bridge, clock, 0.5, target=(0, -65, 40))
    assert len(driver.setpoints) == n
    assert bridge.handle(Message("/resume")).args == ("Resumed",)
    run(bridge, clock, 0.5, target=(0, -65, 40))
    assert len(driver.setpoints) > n
    assert bridge.mode == "follow"


def test_resume_refused_during_protective_stop():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    driver.trigger_protective_stop()
    run(bridge, clock, 0.1, target=(0, -65, 40))
    reply = bridge.handle(Message("/resume"))
    assert reply.args[0].startswith("Cannot resume")


def test_unknown_poses_and_clips_are_refused_without_motion():
    bridge, driver, clock = make_bridge()
    reply = bridge.handle(Message("/pose", ("home",)))
    assert reply.args[0] == 'Error: No clip or pose named "home". None are saved yet.'
    reply = bridge.handle(Message("/clip/play", ("wave", 0.5)))
    assert reply.args[0].startswith('Error: No clip or pose named "wave"')
    assert driver.setpoints == [] and driver.joint_setpoints == []


def test_state_message_reports_the_position_in_cm_and_the_mode():
    bridge, driver, clock = make_bridge()
    assert bridge.state_message().args == (0.0, -65.0, 40.0, "idle", 0, 0.0, 0.0, 0.0)
    bridge.handle(Message("/target", (40, -40, 65)))
    msg = bridge.state_message()
    assert msg.args[3:5] == ("approach", 1)


def test_status_updates_report_changes_once():
    bridge, driver, clock = make_bridge()
    assert [m.args[0] for m in bridge.status_updates()] == ["Idle, waiting for targets"]
    assert bridge.status_updates() == []
    run(bridge, clock, 0.2, target=(0, -65, 40))
    assert [m.args[0] for m in bridge.status_updates()] == ["Following"]
    run(bridge, clock, 0.4)  # watchdog
    texts = [m.args[0] for m in bridge.status_updates()]
    assert texts == ["Paused: No targets for the watchdog timeout"]  # said once, not twice
    assert bridge.mode == "paused"
    assert bridge.snapshot()["status_text"].startswith("Paused. Targets stopped")
    run(bridge, clock, 0.2, target=(0, -65, 40))  # targets come back
    assert bridge.mode == "follow"


def test_rejection_status_is_throttled():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    bridge.status_updates()
    bridge.handle(Message("/target", (40, -40, 65)))
    assert bridge.status_updates()[0].args[0].startswith("Rejected:")
    bridge.handle(Message("/target", (40, -40, 65)))
    assert bridge.status_updates() == []


def test_shutdown_stops_before_disconnecting():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    bridge.shutdown()
    assert driver.calls.index("servo_stop") < driver.calls.index("disconnect")
    assert driver.calls[-1] == "disconnect"


def test_servo_loop_error_stops_and_latches():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    bridge.fault(RuntimeError("boom"))
    assert bridge.gate.latched
    assert "boom" in bridge.gate.latch_reason
    assert driver.calls[-1] == "servo_stop"


def test_real_servo_loop_runs_and_stops():
    config = make_config()
    driver = FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))
    bridge = Bridge(config, driver)
    bridge.start()
    try:
        assert bridge.snapshot()["servo"]["running"]
    finally:
        bridge.shutdown()
    assert not bridge.snapshot()["servo"]["running"]


def test_every_tick_sends_a_keepalive_even_when_idle(config):
    from ur_robot_bridge.bridge import Bridge
    from ur_robot_bridge.driver.fake import FakeDriver

    driver = FakeDriver(tcp_offset=config.tool.tcp_offset)
    bridge = Bridge(config, driver)
    bridge.start(run_loop=False)
    for _ in range(5):
        bridge.tick()
    assert driver.keepalives == 5
    assert not driver.setpoints


def test_status_has_the_arm_and_the_latest_target_for_the_3d_view():
    bridge, driver, clock = make_bridge()
    snap = bridge.snapshot()
    assert snap["target"] is None
    assert len(snap["arm"]) == 8 and snap["arm"][0] == [0.0, 0.0, 0.0]
    assert dist(snap["arm"][-1], snap["position"]) < 1e-3  # the chain ends at the TCP
    assert snap["workspace"]["table_z"] == bridge.config.limits.table_z
    bridge.handle(Message("/target", (72, -65, 40)))  # past +x, so clamped
    clock.t += 0.5
    t = bridge.snapshot()["target"]
    assert t["requested"][0] > 0.4 and t["accepted"][0] == 0.4
    assert t["age"] == 0.5


def test_status_has_the_table_and_the_gripper_for_the_3d_view():
    bridge, driver, clock = make_bridge()
    snap = bridge.snapshot()
    assert snap["table"]["min"] == [-1.22, -1.22, bridge.config.limits.table_z]
    assert snap["table"]["max"] == [1.22, 1.22, bridge.config.limits.table_z]
    assert snap["table"]["hole"] == pytest.approx(0.24)
    assert snap["gripper_model"] == "2F-140"
    assert snap["flange_axes"] == snap["axes"]  # the example's TCP is straight out of the flange


def test_the_gripper_is_drawn_on_the_flange_when_the_tcp_is_turned():
    config = make_config(tool={"tcp_offset": [0, 0, 19.4, 0, 0, 90]})
    bridge = Bridge(config, FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0), tcp_offset=config.tool.tcp_offset))
    bridge.start(run_loop=False)
    snap = bridge.snapshot()
    # The TCP's x is a quarter turn from the flange's, so it is the flange's y.
    assert snap["axes"]["x"] == pytest.approx(snap["flange_axes"]["y"], abs=1e-3)
    assert snap["axes"]["z"] == pytest.approx(snap["flange_axes"]["z"], abs=1e-3)


def test_a_real_arm_with_no_gripper_set_shows_no_gripper():
    config = make_config(robot={"target": "robot", "host": "127.0.0.1"}, gripper={"enabled": False})
    assert Bridge(config, FakeDriver())._gripper_model() is None
    config = make_config(gripper={"enabled": False})  # URSim's arm is shown with the course's gripper
    assert Bridge(config, FakeDriver())._gripper_model() == "2F-140"


def test_wrist3_far_from_zero_is_warned_about_at_start():
    import math

    from ur_robot_bridge import kinematics
    from ur_robot_bridge.driver.fake import SEED_Q

    config = make_config()
    driver = FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))
    q = list(kinematics.inverse_near((0.0, -0.65, 0.4, 3.1416, 0.0, 0.0), SEED_Q, config.tool.tcp_offset))
    q[5] = math.radians(-300)  # the tool stays put and turns; the wrist is wound most of a turn
    driver.set_joints(q)
    bridge = Bridge(config, driver, clock=Clock())
    bridge.start(run_loop=False)
    assert any(w.startswith("Wrist 3 is at") for w in bridge.snapshot()["warnings"])
    bridge2, _, _ = make_bridge()
    assert not any(w.startswith("Wrist 3") for w in bridge2.snapshot()["warnings"])


# Who can clear a stop. A sender's /resume clears only a stop that a sender's
# /stop made. Every other stop is cleared at the window.

WINDOW_ONLY = "Cannot resume: Stopped at the window or by the robot"


def _sender_resume(bridge):
    return bridge.handle(Message("/resume")).args[0]


def test_a_sender_can_clear_its_own_stop():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    assert bridge.handle(Message("/stop")).args[0] == "Stopped. Send /resume to continue."
    assert bridge.snapshot()["sender_can_resume"]
    assert _sender_resume(bridge) == "Resumed"


def test_a_sender_cannot_clear_a_window_stop():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    bridge.stop("Stop button")
    assert not bridge.snapshot()["sender_can_resume"]
    assert _sender_resume(bridge).startswith(WINDOW_ONLY)
    assert bridge.mode == "stopped"
    n = len(driver.setpoints)
    run(bridge, clock, 0.3, target=(0, -65, 40))
    assert len(driver.setpoints) == n  # still stopped
    assert bridge.resume().args == ("Resumed",)  # the window can
    run(bridge, clock, 0.3, target=(0, -65, 40))
    assert bridge.mode == "follow"


def test_a_window_stop_wins_over_a_sender_stop_either_way_round():
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/stop"))
    bridge.stop("Stop button")
    assert _sender_resume(bridge).startswith(WINDOW_ONLY)
    bridge.resume()

    bridge.stop("Stop button")
    assert bridge.handle(Message("/stop")).args[0] == "Stopped. Resume at the window to continue."
    assert _sender_resume(bridge).startswith(WINDOW_ONLY)
    assert bridge.resume().args == ("Resumed",)
    # After the window resumes, the next sender stop is the sender's again.
    bridge.handle(Message("/stop"))
    assert _sender_resume(bridge) == "Resumed"


def test_a_sender_cannot_clear_a_protective_stop_after_the_pendant_does():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    driver.trigger_protective_stop()
    run(bridge, clock, 0.1, target=(0, -65, 40))
    driver.clear_protective_stop()  # cleared on the pendant
    assert _sender_resume(bridge).startswith(WINDOW_ONLY)
    assert bridge.resume().args == ("Resumed",)


def test_a_sender_cannot_clear_a_lost_connection_stop():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    driver.drop_connection()
    run(bridge, clock, 0.1, target=(0, -65, 40))
    assert bridge.gate.latched
    driver.connect()
    assert _sender_resume(bridge).startswith(WINDOW_ONLY)


def test_a_sender_cannot_clear_an_internal_error_stop():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    bridge.fault(RuntimeError("test"))
    assert bridge.gate.latch_reason == "Internal error: test"
    assert _sender_resume(bridge).startswith(WINDOW_ONLY)
    assert bridge.resume().args == ("Resumed",)


def test_a_sender_cannot_clear_a_gate_refusal():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2, target=(0, -65, 40))
    # A setpoint the gate refuses (here not a number) is a bug, so the gate latches.
    try:
        bridge.gate.servo_to((float("nan"), -0.65, 0.4), bridge.follow._turn.orientation)
    except Exception:
        pass
    assert bridge.gate.latched
    assert _sender_resume(bridge).startswith(WINDOW_ONLY)


def test_a_sender_stop_reply_tells_a_window_stop_apart():
    bridge, driver, clock = make_bridge()
    bridge.stop("Stop button")
    assert "Resume at the window" in bridge.handle(Message("/stop")).args[0]


def _stall_while_following(bridge, clock, seconds=3.0):
    run(bridge, clock, 1.0, target=(0, -65, 40))
    assert bridge.mode == "follow"
    bridge.status_updates()
    clock.t += seconds  # the whole process froze: no ticks, no messages handled


def _burst(bridge, target=(2, -65, 40), n=90):
    """The targets that queued up during a stall, read all at once."""
    return [bridge.handle(Message("/target", target)) for _ in range(n)]


def test_stall_noticed_by_the_servo_loop_pauses_and_drops_the_backlog():
    bridge, driver, clock = make_bridge()
    _stall_while_following(bridge, clock)
    bridge.tick()  # the servo loop runs first
    assert bridge.mode == "paused"
    sent = len(driver.setpoints)
    _burst(bridge)
    run(bridge, clock, 0.3)
    assert bridge.mode == "paused"
    assert len(driver.setpoints) == sent
    assert bridge.snapshot()["recent"][-1]["result"].startswith("Dropped")


def test_stall_noticed_by_a_message_pauses_before_it_moves_the_arm():
    bridge, driver, clock = make_bridge()
    _stall_while_following(bridge, clock)
    sent = len(driver.setpoints)
    _burst(bridge)  # messages are read before the servo loop runs again
    assert bridge.mode == "paused"
    run(bridge, clock, 0.3)
    assert len(driver.setpoints) == sent
    texts = [m.args[0] for m in bridge.status_updates()]
    assert texts == ["Paused: The bridge stalled for 3.0 s, so targets sent meanwhile were dropped"]


def test_targets_after_the_stall_move_the_arm_again():
    bridge, driver, clock = make_bridge()
    _stall_while_following(bridge, clock)
    _burst(bridge)
    run(bridge, clock, 0.6)  # the hold ends
    run(bridge, clock, 0.5, target=(0, -65, 40))
    assert bridge.mode == "follow"


def test_stall_while_idle_is_reported_and_moves_nothing():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.1)
    clock.t += 2.0
    _burst(bridge, target=(0, -65, 40), n=5)
    run(bridge, clock, 0.3)
    assert bridge.mode == "idle"
    assert driver.setpoints == []
    assert any("stalled" in m.args[0] for m in bridge.status_updates())


def test_a_late_tick_under_the_watchdog_timeout_is_not_a_stall():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 1.0, target=(0, -65, 40))
    clock.t += 0.2
    assert bridge.handle(Message("/target", (0, -65, 40))) is None
    assert bridge.snapshot()["recent"][-1]["result"] == "Following"
    run(bridge, clock, 0.2, target=(0, -65, 40))
    assert bridge.mode == "follow"
