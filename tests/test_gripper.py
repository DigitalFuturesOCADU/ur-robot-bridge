"""Gripper messages, caps, stop behaviour, and the URCap protocol.

URSim cannot simulate the gripper, so these use a fake gripper and a fake
URCap socket on localhost. The register mapping and the hold on stop need a
hardware check.
"""

import random
import socket
import threading
import time

import pytest

from ur_robot_bridge.config import ConfigError
from ur_robot_bridge.gripper import MODELS, FakeGripper, GripperMove, RobotiqGripper, to_registers
from ur_robot_bridge.limits import GripperGate, MotionRefused
from ur_robot_bridge.messages import Gripper, Message, MessageError, parse_command

from .conftest import make_config
from .test_bridge import make_bridge

M = MODELS["2F-140"]


def run_for(bridge, clock, seconds):
    dt = bridge.config.servo.dt
    end = clock.t + seconds
    while clock.t < end:
        bridge.tick()
        clock.t += dt


# Messages


def test_gripper_messages():
    assert parse_command(Message("/gripper", (0.5,))) == Gripper(0.5, 1.0, 1.0)
    assert parse_command(Message("/gripper", (1, 0.2, 0.3))) == Gripper(1.0, 0.2, 0.3)
    assert parse_command(Message("/gripper/open", ())) == Gripper(0.0)
    assert parse_command(Message("/gripper/close", (0.5,))) == Gripper(1.0, 0.5, 1.0)


@pytest.mark.parametrize(
    "msg",
    [Message("/gripper", ()), Message("/gripper", (1, 1, 1, 1)), Message("/gripper", ("a",)),
     Message("/gripper/open", (1, 1, 1)), Message("/gripper/close", (float("nan"),))],
)
def test_bad_gripper_messages(msg):
    with pytest.raises(MessageError):
        parse_command(msg)


# Caps


def test_gate_never_exceeds_the_configured_caps():
    cfg = make_config().gripper
    fake = FakeGripper(M)
    gate = GripperGate(fake, cfg)
    rng = random.Random(2)
    for _ in range(500):
        gate.move(rng.uniform(-2, 3), rng.uniform(-2, 3), rng.uniform(-2, 3))
    for m in fake.moves:
        assert 0.0 <= m.closed <= 1.0
        assert M.min_speed <= m.speed <= cfg.max_speed + 1e-12
        assert M.min_force <= m.force <= cfg.max_force + 1e-12
    assert gate.clamped > 0
    with pytest.raises(MotionRefused):
        gate.move(float("inf"))


def test_full_speed_and_force_mean_the_configured_caps():
    cfg = make_config(gripper={"max_speed": 5.0, "max_force": 25.0}).gripper  # cm/s, N
    fake = FakeGripper(M)
    move = GripperGate(fake, cfg).move(1.0, 1.0, 1.0)
    assert move.speed == pytest.approx(0.05) and move.force == pytest.approx(25.0)


def test_config_checks_the_caps_against_the_model():
    with pytest.raises(ConfigError):
        make_config(gripper={"max_force": 200.0})
    with pytest.raises(ConfigError):
        make_config(gripper={"max_speed": 1.0})  # cm/s, below the 2F-140's 3
    with pytest.raises(ConfigError):
        make_config(gripper={"model": "3F"})
    looser = make_config(gripper={"max_force": 60.0})
    assert any("gripper.max_force" in w for w in looser.warnings)


def test_register_mapping_covers_the_published_ranges():
    assert to_registers(M, GripperMove(0.0, M.min_speed, M.min_force)) == (0, 0, 0)
    assert to_registers(M, GripperMove(1.0, M.max_speed, M.max_force)) == (255, 255, 255)
    assert to_registers(M, GripperMove(0.5, 0.14, 67.5)) == (128, 128, 128)


# Through the bridge


def test_close_and_open_from_messages():
    bridge, driver, clock = make_bridge()
    g = bridge.gripper.device
    reply = bridge.handle(Message("/gripper/close", ()))
    assert reply.args[0].startswith("Gripper to 1.00")
    run_for(bridge, clock, 3.0)
    assert g.state().closed == 1.0
    assert bridge.gripper_state_message().args == (1.0, 0, 0, 1)
    bridge.handle(Message("/gripper", (0.25,)))
    run_for(bridge, clock, 3.0)
    assert g.state().closed == pytest.approx(0.25)


def test_closing_on_an_object_reports_holding():
    bridge, driver, clock = make_bridge()
    g = bridge.gripper.device
    g.object_at = 0.6
    bridge.handle(Message("/gripper/close", ()))
    run_for(bridge, clock, 3.0)
    assert g.state().closed == pytest.approx(0.6)
    snap = bridge.snapshot()["gripper"]
    assert snap["holding"] and snap["text"] == "Holding an object"
    assert bridge.gripper_state_message().args[1:3] == (1, 0)


def test_stop_holds_a_moving_gripper_where_it_is():
    bridge, driver, clock = make_bridge()
    g = bridge.gripper.device
    bridge.handle(Message("/gripper/close", (0.2,)))  # slow
    run_for(bridge, clock, 0.5)
    partway = g.state().closed
    assert 0 < partway < 1
    bridge.handle(Message("/stop", ()))
    assert g.holds == 1
    run_for(bridge, clock, 2.0)
    assert g.state().closed == pytest.approx(partway, abs=1e-3)


def test_stop_keeps_a_grip_on_an_object():
    bridge, driver, clock = make_bridge()
    g = bridge.gripper.device
    g.object_at = 0.5
    bridge.handle(Message("/gripper/close", ()))
    run_for(bridge, clock, 3.0)
    bridge.handle(Message("/stop", ()))
    run_for(bridge, clock, 1.0)
    assert g.state().holding and g.state().closed == pytest.approx(0.5)


def test_senders_are_ignored_while_stopped_but_the_window_still_works():
    bridge, driver, clock = make_bridge()
    g = bridge.gripper.device
    bridge.handle(Message("/stop", ()))
    reply = bridge.handle(Message("/gripper/close", ()))
    assert "ignored while stopped" in reply.args[0]
    assert g.moves == []
    assert bridge.gripper_move(1.0).startswith("Gripper to")
    assert len(g.moves) == 1
    bridge.handle(Message("/resume", ()))
    bridge.handle(Message("/gripper/open", ()))
    assert len(g.moves) == 2


def test_protective_stop_holds_the_gripper():
    bridge, driver, clock = make_bridge()
    g = bridge.gripper.device
    bridge.handle(Message("/gripper/close", (0.2,)))
    run_for(bridge, clock, 0.3)
    driver.trigger_protective_stop()
    run_for(bridge, clock, 0.1)
    assert g.holds == 1  # the arm was idle, so only the gripper had anything to stop
    run_for(bridge, clock, 1.0)
    assert g.holds == 1  # once per stop


def test_shutdown_holds_the_gripper():
    bridge, driver, clock = make_bridge()
    bridge.shutdown()
    assert bridge.gripper.device.holds == 1


def test_not_activated_refuses_until_activated():
    bridge, driver, clock = make_bridge()
    g = bridge.gripper.device
    g.active = False
    reply = bridge.handle(Message("/gripper/close", ()))
    assert reply.args[0].startswith("Gripper not ready: Not activated")
    assert bridge.gripper_activate() == "Activating the gripper"
    assert bridge.handle(Message("/gripper/close", ())).args[0].startswith("Gripper to")


def test_no_gripper_configured():
    bridge, driver, clock = make_bridge(gripper={"enabled": False})
    assert bridge.gripper is None
    assert "no gripper" in bridge.handle(Message("/gripper/open", ())).args[0]
    assert bridge.snapshot()["gripper"] is None
    assert bridge.gripper_state_message() is None


# The URCap protocol, against a stand-in server on localhost


class FakeURCap(threading.Thread):
    """Replies as URCap 3.48.0 did in URSim. Its "ack" has no line ending."""

    def __init__(self, answers=True, ack="ack"):
        super().__init__(daemon=True)
        self.ack = ack
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(1)
        self.port = self.srv.getsockname()[1]
        self.answers = answers
        self.lines = []
        self.vars = {"ACT": 1, "STA": 3, "OBJ": 3, "POS": 0, "FLT": 0, "GTO": 0}

    def run(self):
        conn, _ = self.srv.accept()
        buf = b""
        with conn:
            while True:
                data = conn.recv(256)
                if not data:
                    return
                buf += data
                while b"\n" in buf:
                    line, buf = buf.split(b"\n", 1)
                    text = line.decode()
                    self.lines.append(text)
                    words = text.split()
                    if words[0] == "GET":
                        value = self.vars.get(words[1]) if self.answers else None
                        reply = f"{words[1]} {value}\n" if value is not None else f"{words[1]} ?\n"
                    else:
                        for k, v in zip(words[1::2], words[2::2]):
                            self.vars[k] = int(v)
                        reply = self.ack
                    conn.sendall(reply.encode())


def wait_for(cond, timeout=3.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if cond():
            return True
        time.sleep(0.02)
    return False


def test_robotiq_protocol_moves_and_reads_state():
    urcap = FakeURCap()
    urcap.start()
    g = RobotiqGripper("127.0.0.1", M, port=urcap.port)
    g.start()
    try:
        assert wait_for(lambda: g.state().active)
        g.send_move(GripperMove(1.0, M.max_speed, M.max_force))
        assert wait_for(lambda: any(line.startswith("SET POS") for line in urcap.lines))
        assert "SET POS 255 SPE 255 FOR 255 GTO 1" in urcap.lines
        urcap.vars.update(POS=140, OBJ=2)
        assert wait_for(lambda: g.state().holding)
        assert g.state().closed == pytest.approx(140 / 255)
    finally:
        g.close()


@pytest.mark.parametrize("ack", ["ack", "ack\n"])
def test_robotiq_connection_stays_up_after_a_move(ack):
    urcap = FakeURCap(ack=ack)
    urcap.start()
    g = RobotiqGripper("127.0.0.1", M, port=urcap.port)
    g.start()
    try:
        assert wait_for(lambda: g.state().active)
        g.send_move(GripperMove(1.0, 0.1, 40))
        assert wait_for(lambda: g.state().requested == 1.0, timeout=0.5)
        # A stop straight after a move must reach the fingers at once.
        urcap.vars.update(OBJ=0, POS=90)
        assert wait_for(lambda: g.state().moving, timeout=0.5)
        g.send_hold()
        assert wait_for(lambda: "SET POS 90 GTO 1" in urcap.lines, timeout=0.5)
        assert g.state().connected and g.state().active
    finally:
        g.close()


def test_robotiq_is_not_moving_before_its_first_move():
    urcap = FakeURCap()
    urcap.vars.update(OBJ=0, GTO=0)  # as just after activation
    urcap.start()
    g = RobotiqGripper("127.0.0.1", M, port=urcap.port)
    g.start()
    try:
        assert wait_for(lambda: g.state().active)
        assert not g.state().moving
        g.send_hold()
        time.sleep(0.2)
        assert not any(line.startswith("SET") for line in urcap.lines)
    finally:
        g.close()


def test_robotiq_hold_sets_the_current_position_only_while_moving():
    urcap = FakeURCap()
    urcap.vars.update(GTO=1, OBJ=0, POS=90)  # moving
    urcap.start()
    g = RobotiqGripper("127.0.0.1", M, port=urcap.port)
    g.start()
    try:
        assert wait_for(lambda: g.state().moving)
        g.send_hold()
        assert wait_for(lambda: "SET POS 90 GTO 1" in urcap.lines)
    finally:
        g.close()


def test_robotiq_with_no_gripper_answering_as_in_ursim():
    urcap = FakeURCap(answers=False)
    urcap.start()
    g = RobotiqGripper("127.0.0.1", M, port=urcap.port)
    g.start()
    try:
        assert wait_for(lambda: g.state().connected)
        time.sleep(0.2)
        s = g.state()
        assert not s.found and not s.active
        g.send_move(GripperMove(1.0, 0.1, 20))
        time.sleep(0.2)
        assert not any(line.startswith("SET") for line in urcap.lines)
    finally:
        g.close()


def test_robotiq_reports_a_missing_urcap():
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]  # nothing listens here once closed
    g = RobotiqGripper("127.0.0.1", M, port=port)
    g.start()
    try:
        assert wait_for(lambda: "Lost the gripper connection" in g.state().text)
        assert not g.state().connected
    finally:
        g.close()
