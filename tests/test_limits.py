import math
import random

import pytest

from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.limits import (
    Limiter,
    MotionGate,
    MotionProfile,
    MotionRefused,
    TcpMismatch,
    Verdict,
    Workspace,
)
from ur_robot_bridge.limits import OrientationProfile
from ur_robot_bridge.rotation import angle_between, angular_velocity, quat_from_rotvec
from ur_robot_bridge.vec import dist, norm, sub

from .conftest import make_config

Q = quat_from_rotvec((3.1416, 0.0, 0.0))  # tool down, as in the example config
BOX = Workspace((-0.4, -0.9, 0.15), (0.4, -0.4, 0.8))


# Workspace


def test_normalized_conversion_round_trip():
    assert BOX.from_normalized((0, 0, 0)) == pytest.approx((-0.4, -0.9, 0.15))
    assert BOX.from_normalized((1, 1, 1)) == pytest.approx((0.4, -0.4, 0.8))
    assert BOX.from_normalized((0.5, 0.5, 0.5)) == pytest.approx((0.0, -0.65, 0.475))
    p = (0.1, -0.7, 0.3)
    assert BOX.from_normalized(BOX.to_normalized(p)) == pytest.approx(p)


def test_clamp_reports_clamping():
    assert BOX.clamp((0.0, -0.65, 0.4)) == ((0.0, -0.65, 0.4), False)
    p, clamped = BOX.clamp((1.0, -0.2, 0.0))
    assert p == (0.4, -0.4, 0.15)
    assert clamped


# Target checks


@pytest.fixture
def limiter():
    return Limiter(make_config().limits)


def test_first_target_near_the_tcp_follows(limiter):
    c = limiter.check_target((0.0, -0.65, 0.43), last_accepted=None, actual=(0.0, -0.65, 0.4))
    assert c.verdict is Verdict.FOLLOW


def test_first_target_far_from_the_tcp_approaches(limiter):
    c = limiter.check_target((0.3, -0.5, 0.6), last_accepted=None, actual=(0.0, -0.65, 0.4))
    assert c.verdict is Verdict.APPROACH
    assert c.point == (0.3, -0.5, 0.6)


def test_far_jump_while_following_is_rejected(limiter):
    c = limiter.check_target((0.3, -0.5, 0.6), last_accepted=(0.0, -0.65, 0.4), actual=(0.0, -0.65, 0.4))
    assert c.verdict is Verdict.REJECT
    assert "step limit" in c.reason


def test_small_step_while_following_is_accepted(limiter):
    c = limiter.check_target((0.04, -0.65, 0.4), last_accepted=(0.0, -0.65, 0.4), actual=(0.3, -0.5, 0.6))
    assert c.verdict is Verdict.FOLLOW


def test_step_is_measured_after_clamping(limiter):
    # Far outside the box, but it clamps to a point next to the last target.
    c = limiter.check_target((5.0, -0.65, 0.4), last_accepted=(0.38, -0.65, 0.4), actual=(0.38, -0.65, 0.4))
    assert c.verdict is Verdict.FOLLOW
    assert c.clamped
    assert c.point == (0.4, -0.65, 0.4)


@pytest.mark.parametrize("bad", [(math.nan, 0, 0), (0, math.inf, 0), (0, 0), (0, 0, 0, 0)])
def test_bad_targets_are_rejected(limiter, bad):
    c = limiter.check_target(bad, last_accepted=None, actual=(0.0, -0.65, 0.4))
    assert c.verdict is Verdict.REJECT


# Motion profile


def test_profile_respects_caps_and_arrives_without_overshoot():
    rng = random.Random(2)
    dt, vmax, amax = 1 / 250, 0.25, 0.5
    prof = MotionProfile(amax)
    prof.reset((0.0, -0.65, 0.4))
    prev, prev_v = prof.position, (0.0, 0.0, 0.0)
    for _ in range(5):
        goal, _ = BOX.clamp((rng.uniform(-1, 1), rng.uniform(-1, 0), rng.uniform(0, 1)))
        start_dist = dist(prev, goal)
        for _ in range(4000):
            p = prof.step(goal, vmax, dt)
            v = tuple(x / dt for x in sub(p, prev))
            assert norm(v) <= vmax * (1 + 1e-9)
            assert norm(sub(v, prev_v)) / dt <= amax * (1 + 1e-9)
            assert dist(p, goal) <= start_dist + 1e-9
            prev, prev_v = p, v
        assert dist(prof.position, goal) < 1e-5


# Motion gate


def test_gate_sends_the_orientation_it_is_given(gate, driver):
    start, q = gate.begin()
    gate.servo_to((start[0] + 5e-6, start[1], start[2]), q)
    sent = quat_from_rotvec(driver.setpoints[-1][3:])
    assert angle_between(sent, Q) < 1e-9  # 3.1416 rad comes back as the same turn the other way


def test_gate_refuses_before_begin(gate, driver):
    with pytest.raises(MotionRefused, match="begin"):
        gate.servo_to((0.0, -0.65, 0.4), Q)
    assert gate.latched
    assert driver.calls[-1] == "servo_stop"


def test_gate_refuses_outside_the_box(gate, driver):
    gate.begin()
    with pytest.raises(MotionRefused, match="outside"):
        gate.servo_to((0.0, -0.65, 0.1), Q)
    assert gate.latched
    assert "servo_l" not in driver.calls


def test_gate_refuses_a_step_over_the_speed_cap(gate, config):
    start, q = gate.begin()
    too_far = config.limits.max_speed * gate.dt * 1.5
    with pytest.raises(MotionRefused, match="speed"):
        gate.servo_to((start[0] + too_far, start[1], start[2]), q)
    assert gate.latched


def test_gate_refuses_a_change_over_the_accel_cap(gate, config):
    start, q = gate.begin()
    # A full-speed step straight from rest needs far more than max_accel.
    step = config.limits.max_speed * gate.dt
    with pytest.raises(MotionRefused, match="acceleration"):
        gate.servo_to((start[0] + step, start[1], start[2]), q)


def test_gate_refuses_non_finite(gate):
    gate.begin()
    with pytest.raises(MotionRefused):
        gate.servo_to((math.nan, -0.65, 0.4), Q)


def test_gate_stops_on_protective_stop(gate, driver):
    gate.begin()
    driver.trigger_protective_stop()
    with pytest.raises(MotionRefused, match="Protective"):
        gate.servo_to((0.0, -0.65, 0.4), Q)
    assert gate.latched
    with pytest.raises(MotionRefused, match="pendant"):
        gate.resume()
    driver.clear_protective_stop()
    gate.resume()
    assert not gate.latched


def test_gate_stops_on_lost_connection(gate, driver):
    gate.begin()
    driver.drop_connection()
    with pytest.raises(MotionRefused, match="connection"):
        gate.servo_to((0.0, -0.65, 0.4), Q)
    assert gate.latched


def test_latched_gate_refuses_until_resume(gate):
    gate.stop("Stop button", latch=True)
    with pytest.raises(MotionRefused, match="Resume"):
        gate.begin()
    gate.resume()
    gate.begin()


def test_tcp_mismatch_refuses_to_drive(config):
    driver = FakeDriver(tcp_offset=(0.0, 0.0, 0.0, 0.0, 0.0, 0.0))
    gate = MotionGate(driver, config)
    with pytest.raises(TcpMismatch, match="tcp_offset"):
        gate.connect()
    assert gate.latched
    with pytest.raises(MotionRefused):
        gate.begin()
    with pytest.raises(TcpMismatch):
        gate.resume()


def test_unchecked_tcp_refuses_to_drive(config):
    driver = FakeDriver()
    driver.connect()
    gate = MotionGate(driver, config)
    with pytest.raises(MotionRefused, match="TCP"):
        gate.begin()


def test_shutdown_stops_before_disconnecting(gate, driver):
    gate.shutdown()
    i_stop = driver.calls.index("servo_stop")
    assert i_stop < driver.calls.index("stop_script") < driver.calls.index("disconnect")


def test_stop_never_raises(gate, driver):
    def broken(decel):
        raise RuntimeError("socket closed")

    driver.servo_stop = broken
    gate.stop("test", latch=True)
    assert gate.latched


# Orientation


def test_orientation_profile_turns_half_a_turn_within_caps():
    dt, wmax, amax = 1 / 250, 0.3, 1.0
    start = quat_from_rotvec((0.0, math.pi, 0.0))
    goal = quat_from_rotvec((math.pi, 0.0, 0.0))
    assert math.degrees(angle_between(start, goal)) == pytest.approx(180, abs=0.01)
    prof = OrientationProfile(amax)
    prof.reset(start)
    prev, prev_w = start, (0.0, 0.0, 0.0)
    for _ in range(int(20 / dt)):
        q = prof.step(goal, wmax, dt)
        w = angular_velocity(prev, q, dt)
        assert norm(w) <= wmax * (1 + 1e-6)
        assert norm(sub(w, prev_w)) / dt <= amax * (1 + 1e-6) + 1e-6
        prev, prev_w = q, w
    assert angle_between(prof.orientation, goal) < 1e-4


def test_gate_refuses_a_fast_turn(gate):
    start, q = gate.begin()
    turned = quat_from_rotvec((3.1416, 0.0, 0.05))
    with pytest.raises(MotionRefused, match="angular speed"):
        gate.servo_to(start, turned)
    assert gate.latched


def test_gate_will_not_begin_outside_the_box(gate, driver):
    driver.move_by_hand((0.0, -0.6, 0.07, 3.1416, 0.0, 0.0))
    with pytest.raises(MotionRefused, match="outside the workspace box.*teach pendant"):
        gate.begin()
    assert gate.latched
    assert not driver.setpoints


def test_bounded_profile_never_leaves_the_box_and_keeps_the_accel_cap():
    # Regression: a goal that stops at a face while the setpoint still moves
    # toward it let the setpoint coast just past the face, and the gate latched.
    lo, hi = (-0.4, -0.9, 0.15), (0.4, -0.4, 0.65)
    rng = random.Random(3)
    dt, a, vmax = 0.004, 0.5, 0.25
    for trial in range(30):
        prof = MotionProfile(a, (lo, hi))
        prof.reset((rng.uniform(-0.3, 0.3), rng.uniform(-0.8, -0.5), rng.uniform(0.2, 0.6)))
        prev_v = (0.0, 0.0, 0.0)
        goal = prof.position
        for i in range(2500):
            if i % 150 == 0:  # a new goal on or near a face or corner every 0.6 s
                goal = tuple(rng.choice((l, h, rng.uniform(l, h))) for l, h in zip(lo, hi))
            p = prof.step(goal, vmax, dt)
            assert all(l - 1e-9 <= v <= h + 1e-9 for v, l, h in zip(p, lo, hi)), (trial, i, p)
            assert norm(prof.velocity) <= vmax * (1 + 1e-9)
            assert norm(sub(prof.velocity, prev_v)) / dt <= a * (1 + 1e-9)
            prev_v = prof.velocity


def test_tool_angles_round_trip():
    from ur_robot_bridge.rotation import tool_angles, tool_orientation

    base = quat_from_rotvec((math.pi, 0.0, 0.0))  # pointing down
    rng = random.Random(5)
    for _ in range(200):
        a = (rng.uniform(-1.6, 1.6), rng.uniform(-0.6, 0.6), rng.uniform(-0.6, 0.6))
        assert tool_angles(base, tool_orientation(base, *a)) == pytest.approx(a, abs=1e-9)
