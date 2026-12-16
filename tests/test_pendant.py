"""The pendant and the bridge on one robot.

Jogging or running a program on the pendant ends the bridge's control script
(seen in URSim). The bridge notices, stops, and takes control back when the
window's Resume is pressed. Moves and poses end only when the robot, which
trails its setpoints, has caught up. Further behind with the pendant's speed
slider turned down, also seen in URSim.
"""

import math
from collections import deque

import pytest

from ur_robot_bridge.bridge import Bridge
from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.limits import PENDANT_TOOK_CONTROL, SETTLE_M, SETTLE_Q
from ur_robot_bridge.messages import Message

from .conftest import make_config
from .test_bridge import Clock, make_bridge, run
from .test_clips import tick_until_idle, wait_ready
from .test_move import events, move, until_idle

JOGGED = (0.05, -0.65, 0.45, 3.1416, 0.0, 0.0)


def test_jogging_while_idle_stops_the_bridge_with_a_reason():
    bridge, driver, clock = make_bridge()
    run(bridge, clock, 0.2)
    driver.pendant_takes_control(JOGGED)
    run(bridge, clock, 0.2)
    assert bridge.mode == "stopped"
    assert bridge.gate.latch_reason == PENDANT_TOOK_CONTROL
    assert any("The pendant took control" in e for e in events(bridge))
    assert bridge.snapshot()["robot"]["has_control"] is False


def test_a_pose_can_be_saved_where_the_pendant_left_the_arm():
    bridge, driver, clock = make_bridge()
    driver.pendant_takes_control(JOGGED)
    run(bridge, clock, 0.2)
    assert bridge.save_pose("jogged", replace=True) == 'Saved pose "jogged"'
    end = next(i for i in bridge.snapshot()["clips"]["saved"] if i["name"] == "jogged")["end"]
    assert end[:3] == pytest.approx([0.05, -0.65, 0.45], abs=1e-6)


def test_a_sender_cannot_take_control_back():
    bridge, driver, clock = make_bridge()
    driver.pendant_takes_control(JOGGED)
    run(bridge, clock, 0.2)
    reply = bridge.handle(Message("/resume")).args[0]
    assert reply.startswith("Cannot resume") and "Resume there" in reply
    assert "take_control" not in driver.calls
    assert move(bridge, 0, -65, 40).startswith("Cannot move")
    assert driver.setpoints == []


def test_the_window_takes_control_back_without_moving_the_arm():
    bridge, driver, clock = make_bridge()
    driver.pendant_takes_control(JOGGED)
    run(bridge, clock, 0.2)
    assert bridge.resume().args[0] == "Resumed"
    assert "take_control" in driver.calls and not bridge.gate.latched
    run(bridge, clock, 0.5)
    assert driver.setpoints == [] and bridge.mode == "idle"
    assert move(bridge, 0, -65, 40).startswith("Moving to")
    until_idle(bridge, clock)
    assert driver.tcp_pose()[:3] == (0.0, -0.65, 0.4)


def test_the_pendant_taking_over_during_a_move_stops_it():
    bridge, driver, clock = make_bridge()
    move(bridge, 20, -65, 40)
    run(bridge, clock, 0.5)
    sent = len(driver.setpoints)
    driver.pendant_takes_control()
    run(bridge, clock, 0.5)
    assert bridge.mode == "stopped"
    assert len(driver.setpoints) <= sent + 1
    assert "servo_stop" in driver.calls


# The robot trails its setpoints


class TrailingDriver(FakeDriver):
    """A robot that reaches each setpoint `lag` servo periods late."""

    def __init__(self, lag: int, short_by: float = 0.0, **kw) -> None:
        super().__init__(**kw)
        self._behind = deque(maxlen=lag + 1)
        self._short_by = short_by
        self._actual = tuple(self._pose)

    def servo_l(self, pose, dt, lookahead, gain):
        super().servo_l(pose, dt, lookahead, gain)
        self._behind.append(tuple(pose))
        self._actual = self._behind[0]

    def tcp_pose(self):
        self._require_connected()
        x, *rest = self._actual
        return (x - self._short_by, *rest)


def trailing_bridge(lag, short_by=0.0):
    config = make_config()
    driver = TrailingDriver(lag, short_by, pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))
    clock = Clock()
    bridge = Bridge(config, driver, clock=clock)
    bridge.start(run_loop=False)
    return bridge, driver, clock


def test_a_move_holds_its_last_setpoint_until_the_robot_catches_up():
    bridge, driver, clock = trailing_bridge(lag=50)  # 0.2 s behind
    move(bridge, 15, -65, 40)
    until_idle(bridge, clock)
    arrived = [e for e in events(bridge) if e.startswith("Arrived")]
    assert arrived == ["Arrived at [15.0, -65.0, 40.0] cm"]
    assert math.dist(driver.tcp_pose()[:3], (0.15, -0.65, 0.4)) <= SETTLE_M
    goal = driver.setpoints[-1]
    held = 0
    for p in reversed(driver.setpoints):
        if p != goal:
            break
        held += 1
    assert held >= 20  # the final setpoint was sent again while the robot caught up


def test_a_move_the_robot_never_finishes_says_how_far_short():
    # 8 mm short: within the model check before a run, beyond the settle tolerance.
    bridge, driver, clock = trailing_bridge(lag=0, short_by=0.008)
    move(bridge, 15, -65, 40)
    took = until_idle(bridge, clock)
    arrived = [e for e in events(bridge) if e.startswith("Arrived")]
    assert arrived == [
        "Arrived at [15.0, -65.0, 40.0] cm, but the arm stopped 0.8 cm short. "
        "Check that the pendant's speed slider is at 100%"
    ]
    assert took < 10.0 and not bridge.gate.latched


def test_a_pose_waits_for_the_joints_to_arrive():
    bridge, driver, clock = make_bridge()
    bridge.save_pose("start", replace=True)
    move(bridge, 15, -65, 40, 0, 1)
    until_idle(bridge, clock)

    behind: deque = deque(maxlen=40)
    real_servo_j, real_joints = driver.servo_j, driver.joint_positions

    def servo_j(q, *a):
        real_servo_j(q, *a)
        behind.append(tuple(q))

    def joint_positions():
        return behind[0] if behind else real_joints()

    driver.servo_j, driver.joint_positions = servo_j, joint_positions
    bridge.handle(Message("/pose", ["start"]))
    wait_ready(bridge)
    tick_until_idle(bridge, clock)
    assert 'At pose: "start"' in events(bridge)
    # The robot had caught up with the last setpoint before it ended.
    assert max(abs(a - b) for a, b in zip(behind[0], behind[-1])) <= SETTLE_Q


def test_the_window_sees_the_speed_slider():
    bridge, driver, clock = make_bridge()
    driver.speed_fraction = 0.5
    assert bridge.snapshot()["robot"]["speed_fraction"] == 0.5
