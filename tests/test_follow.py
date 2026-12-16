import math

import pytest

from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.limits import MotionGate, Verdict
from ur_robot_bridge.modes.follow import FollowMode, FollowState
from ur_robot_bridge.vec import dist

from .conftest import make_config

START = (0.0, -0.65, 0.4)


class Rig:
    """A follow mode on a fake driver with a simulated clock."""

    def __init__(self, **config_sections):
        self.config = make_config(**config_sections)
        self.driver = FakeDriver(pose=(*START, 3.1416, 0.0, 0.0))
        self.gate = MotionGate(self.driver, self.config)
        self.gate.connect()
        self.follow = FollowMode(self.gate, self.config)
        self.dt = self.config.servo.dt
        self.now = 0.0

    def target(self, p):
        return self.follow.on_target(p, self.now)

    def run(self, seconds, *, target=None, every=1 / 60):
        """Tick the servo loop, optionally sending a fixed target at a sender rate."""
        next_send = self.now
        end = self.now + seconds
        while self.now < end:
            if target is not None and self.now >= next_send:
                self.target(target)
                next_send += every
            self.follow.tick(self.now)
            self.now += self.dt

    @property
    def position(self):
        return self.driver.tcp_pose()[:3]

    def max_setpoint_speed(self):
        pts = [p[:3] for p in self.driver.setpoints]
        return max((dist(a, b) / self.dt for a, b in zip(pts, pts[1:])), default=0.0)


def test_near_target_is_followed_and_reached():
    rig = Rig()
    goal = (0.03, -0.65, 0.4)
    assert rig.target(goal).verdict is Verdict.FOLLOW
    rig.run(2.0, target=goal)
    assert rig.follow.state is FollowState.FOLLOW
    assert dist(rig.position, goal) < 1e-4


def test_far_first_target_approaches_slowly_then_follows():
    rig = Rig()
    goal = (0.3, -0.5, 0.6)
    assert rig.target(goal).verdict is Verdict.APPROACH
    assert rig.follow.state is FollowState.APPROACH
    rig.run(1.0, target=goal)
    assert rig.max_setpoint_speed() <= rig.config.limits.approach_speed * (1 + 1e-9)
    rig.run(12.0, target=goal)
    assert rig.follow.state is FollowState.FOLLOW
    assert dist(rig.position, goal) < 1e-4


def test_setpoints_never_exceed_the_caps():
    rig = Rig()
    # Sweep the target around the box in small steps.
    rig.target(START)
    for i in range(600):
        x = 0.35 * ((i % 200) / 100 - 1)
        rig.run(1 / 60, target=(x, -0.65, 0.4))
    assert rig.max_setpoint_speed() <= rig.config.limits.max_speed * (1 + 1e-9)
    assert not rig.gate.latched


def test_far_jump_is_rejected_and_does_not_feed_the_watchdog():
    rig = Rig()
    rig.run(0.5, target=START)
    check = rig.target((0.3, -0.5, 0.6))
    assert check.verdict is Verdict.REJECT
    assert rig.follow.stats.rejected == 1
    # The sender stays at the far point. Every target is rejected until the
    # watchdog stops the arm, and the next one starts a slow approach.
    rig.run(0.3, target=(0.3, -0.5, 0.6))
    assert rig.gate.stop_count == 1
    assert rig.gate.last_stop_reason.startswith("No targets")
    assert not rig.gate.latched
    assert rig.follow.state is FollowState.APPROACH
    n = len(rig.driver.setpoints)
    rig.run(1.0, target=(0.3, -0.5, 0.6))
    pts = [p[:3] for p in rig.driver.setpoints[n:]]
    fastest = max(dist(a, b) for a, b in zip(pts, pts[1:])) / rig.dt
    assert fastest <= rig.config.limits.approach_speed * (1 + 1e-9)


def test_watchdog_stop_then_next_target_resumes():
    rig = Rig()
    rig.run(0.5, target=(0.02, -0.65, 0.4))
    rig.run(0.3)  # sender goes quiet
    assert rig.follow.state is FollowState.PAUSED
    assert rig.gate.last_stop_reason.startswith("No targets")
    assert not rig.gate.latched
    rig.run(1.0, target=(0.04, -0.65, 0.4))
    assert rig.follow.state is FollowState.FOLLOW
    assert dist(rig.position, (0.04, -0.65, 0.4)) < 1e-3


def test_watchdog_does_not_fire_while_targets_arrive():
    rig = Rig()
    rig.run(3.0, target=START, every=0.2)
    assert rig.follow.state is FollowState.FOLLOW


def test_explicit_stop_latches_until_resume():
    rig = Rig()
    rig.run(0.5, target=START)
    rig.follow.stop("Stop button")
    assert rig.follow.state is FollowState.IDLE
    assert rig.target(START).verdict is Verdict.IGNORED
    rig.run(0.5, target=START)
    assert rig.follow.state is FollowState.IDLE
    rig.follow.resume()
    rig.run(0.5, target=START)
    assert rig.follow.state is FollowState.FOLLOW


def test_protective_stop_latches_until_cleared_and_resumed():
    rig = Rig()
    rig.run(0.5, target=(0.02, -0.65, 0.4))
    rig.driver.trigger_protective_stop()
    rig.run(0.1, target=(0.02, -0.65, 0.4))
    assert rig.follow.state is FollowState.IDLE
    assert rig.gate.latched
    assert rig.target(START).verdict is Verdict.IGNORED
    with pytest.raises(Exception, match="pendant"):
        rig.follow.resume()
    rig.driver.clear_protective_stop()
    rig.follow.resume()
    rig.run(0.5, target=START)
    assert rig.follow.state is FollowState.FOLLOW


def test_clamped_targets_are_counted_and_setpoints_stay_in_the_box():
    rig = Rig()
    rig.driver.move_by_hand((0.0, -0.65, 0.17, 3.1416, 0.0, 0.0))
    rig.run(1.0, target=(0.0, -0.65, -1.0))  # below the table
    assert rig.follow.stats.clamped > 0
    assert all(p[2] >= rig.config.limits.box_min[2] - 1e-9 for p in rig.driver.setpoints)
    assert dist(rig.position, (0.0, -0.65, 0.15)) < 1e-3


def test_arm_moved_by_hand_while_idle_starts_from_where_it_is():
    rig = Rig()
    rig.run(0.5, target=START)
    rig.run(0.3)  # watchdog stop
    rig.driver.move_by_hand((0.2, -0.6, 0.5, 3.1416, 0.0, 0.0))
    assert rig.target((0.21, -0.6, 0.5)).verdict is Verdict.FOLLOW
    rig.run(0.5, target=(0.21, -0.6, 0.5))
    assert not rig.gate.latched


def test_tighter_step_limit_is_used():
    rig = Rig(limits={"max_step": 0.01})
    rig.run(0.5, target=START)
    assert rig.target((0.02, -0.65, 0.4)).verdict is Verdict.REJECT


def test_tool_turns_slowly_to_the_configured_orientation():
    import math

    from ur_robot_bridge.rotation import angle_between, quat_from_rotvec

    rig = Rig()
    # URSim starts with the tool down but turned half a turn about its axis.
    rig.driver.move_by_hand((*START, 0.0, math.pi, 0.0))
    rig.run(1.0, target=START)
    assert not rig.gate.latched
    quats = [quat_from_rotvec(p[3:]) for p in rig.driver.setpoints]
    fastest = max(angle_between(a, b) for a, b in zip(quats, quats[1:])) / rig.dt
    assert fastest <= rig.config.limits.max_angular_speed * (1 + 1e-6)
    rig.run(14.0, target=START)
    goal = quat_from_rotvec(rig.config.tool.orientation)
    assert angle_between(quat_from_rotvec(rig.driver.tcp_pose()[3:]), goal) < 1e-3
    assert not rig.gate.latched


def test_target_pushed_past_a_face_slides_along_it_without_stopping():
    from .test_bridge import make_bridge
    from ur_robot_bridge.messages import Message

    bridge, driver, clock = make_bridge()
    dt = bridge.config.servo.dt
    nxt, i = 0.0, 0
    while clock.t < 15:
        if clock.t >= nxt:  # sweeps out past +x, then slides along that face
            # x in cm runs out to 64, past the +x face at 40, then y slides from -75 to -55
            target = (min(64.0, i * 0.32), -75 + 20 * max(0.0, min(1.0, (i - 200) / 400)), 55)
            bridge.handle(Message("/target", target))
            i += 1
            nxt += 1 / 60
        bridge.tick()
        clock.t += dt
    assert not bridge.gate.latched, bridge.gate.latch_reason
    assert max(p[0] for p in driver.setpoints) <= 0.4
    assert abs(driver.tcp_pose()[0] - 0.4) < 1e-3


def _turn_to(angles_deg, seconds=8.0):
    from .test_bridge import make_bridge
    from ur_robot_bridge.messages import Message

    bridge, driver, clock = make_bridge()
    dt = bridge.config.servo.dt
    nxt = 0.0
    while clock.t < seconds:
        if clock.t >= nxt:
            bridge.handle(Message("/target", (0, -65, 40, *angles_deg)))
            nxt += 1 / 30
        bridge.tick()
        clock.t += dt
    return bridge, driver


def test_tool_turns_and_tilts_to_the_angles_sent_in_degrees():
    from ur_robot_bridge.rotation import quat_from_rotvec, tool_angles

    bridge, driver = _turn_to((60, 10, -15))
    assert not bridge.gate.latched, bridge.gate.latch_reason
    base = quat_from_rotvec(bridge.config.tool.orientation)
    got = tool_angles(base, quat_from_rotvec(driver.tcp_pose()[3:]))
    assert [math.degrees(a) for a in got] == pytest.approx([60, 10, -15], abs=0.05)
    assert bridge.snapshot()["angles"] == pytest.approx([math.radians(a) for a in (60, 10, -15)], abs=1e-3)
    assert bridge.state_message().args[5:] == pytest.approx((60, 10, -15), abs=0.05)


def test_angles_past_the_limits_are_held_to_them_and_counted_as_clamped():
    from ur_robot_bridge.rotation import quat_from_rotvec, tool_angles

    bridge, driver = _turn_to((170, -80, 0))
    lim = bridge.config.limits
    base = quat_from_rotvec(bridge.config.tool.orientation)
    yaw, tx, ty = tool_angles(base, quat_from_rotvec(driver.tcp_pose()[3:]))
    assert yaw == pytest.approx(lim.max_yaw, abs=1e-3) and tx == pytest.approx(-lim.max_tilt, abs=1e-3)
    assert bridge.follow.stats.clamped > 0
    t = bridge.snapshot()["target"]
    assert t["angles_requested"][0] == pytest.approx(math.radians(170), abs=1e-3)
    assert t["angles"][0] == pytest.approx(lim.max_yaw, abs=1e-3)


def test_turns_stay_under_the_angular_caps():
    from ur_robot_bridge.rotation import angle_between, quat_from_rotvec

    bridge, driver = _turn_to((-90, 30, 30), seconds=10)
    dt = bridge.config.servo.dt
    qs = [quat_from_rotvec(p[3:]) for p in driver.setpoints]
    speeds = [angle_between(a, b) / dt for a, b in zip(qs, qs[1:])]
    assert max(speeds) <= bridge.config.limits.max_angular_speed * (1 + 1e-6)


def test_a_large_turn_at_the_start_is_announced():
    from .test_bridge import make_bridge
    from ur_robot_bridge.messages import Message

    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/target", (0, -65, 40, 60)))
    texts = [m.args[0] for m in bridge.status_updates()]
    assert any(t.startswith("The tool turns 60° to the angle sent first") for t in texts), texts
    for _ in range(50):
        bridge.tick()
        clock.t += bridge.config.servo.dt
    bridge.handle(Message("/target", (0, -65, 40, 60)))
    assert "turning the tool" in bridge.snapshot()["status_text"]
    # A small turn is not announced.
    bridge, driver, clock = make_bridge()
    bridge.handle(Message("/target", (0, -65, 40, 10)))
    assert not any("turns" in m.args[0] for m in bridge.status_updates())
