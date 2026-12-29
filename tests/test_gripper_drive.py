"""Live gripper control from Blender, against a stand-in for the URCap and the dashboard.

The stand-in's replies are the ones the real URCap gave in URSim, which ends
"ack" without a line ending. Blender's own part is checked by hand in Blender.
"""

import importlib
import socketserver
import sys
import threading
import time
import types
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parent.parent / "tools" / "station-twin"


@pytest.fixture
def drive(monkeypatch):
    package = types.ModuleType("station_gripper")
    package.__path__ = [str(SCRIPTS)]
    monkeypatch.setitem(sys.modules, "station_gripper", package)
    for name in ("gripper_export", "gripper_drive"):
        monkeypatch.delitem(sys.modules, f"station_gripper.{name}", raising=False)
    module = importlib.import_module("station_gripper.gripper_drive")
    yield module
    for name in ("gripper_export", "gripper_drive"):
        sys.modules.pop(f"station_gripper.{name}", None)


class Robot:
    """The gripper's port and the dashboard's, on free local ports."""

    def __init__(self):
        self.values = {"STA": 3, "GTO": 1, "OBJ": 3, "POS": 51}
        self.safety, self.sets = "NORMAL", []
        robot = self

        class Urcap(socketserver.StreamRequestHandler):
            def handle(self):
                for raw in self.rfile:
                    words = raw.decode().split()
                    if words[0] == "GET":
                        value = robot.values.get(words[1])
                        self.wfile.write(b"?\n" if value is None else f"{words[1]} {value}\n".encode())
                    else:
                        robot.sets.append(raw.decode().strip())
                        self.wfile.write(b"ack")

        class Dashboard(socketserver.StreamRequestHandler):
            def handle(self):
                self.wfile.write(b"Connected: Universal Robots Dashboard Server\n")
                for _ in self.rfile:
                    self.wfile.write(f"Safetystatus: {robot.safety}\n".encode())

        self.servers = [socketserver.ThreadingTCPServer(("127.0.0.1", 0), h) for h in (Urcap, Dashboard)]
        for server in self.servers:
            server.daemon_threads = True
            threading.Thread(target=server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True).start()
        self.ports = [server.server_address[1] for server in self.servers]

    def close(self):
        for server in self.servers:
            server.shutdown()
            server.server_close()


@pytest.fixture
def robot():
    r = Robot()
    yield r
    r.close()


@pytest.fixture
def control(drive, robot):
    c = drive.Control(lambda host: drive.Link(host, *robot.ports))
    yield c
    c.stop()


def until(condition, timeout=3.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


HOST = "127.0.0.1"


def started(control):
    """Turn control on and return the amount it shows first."""
    control.start(HOST)
    until(lambda: control.link.ready)
    return control.tick(HOST, 0.9, 10, 40)


def test_turning_it_on_shows_the_real_opening_and_moves_nothing(control, robot):
    shown = started(control)
    assert shown == pytest.approx(51 / 255)
    for _ in range(5):
        assert control.tick(HOST, shown, 10, 40) is None
        time.sleep(0.03)
    assert robot.sets == []


def test_a_change_moves_the_gripper_and_the_connection_stays_up(control, robot):
    started(control)
    control.tick(HOST, 1.0, 10, 40)
    until(lambda: robot.sets)
    assert robot.sets == ["SET POS 255 SPE 81 FOR 67 GTO 1"]
    control.tick(HOST, 0.5, 10, 40)
    until(lambda: len(robot.sets) == 2)
    assert control.link.ended is None


def test_speed_and_force_stop_at_the_caps(drive):
    assert drive.command(2.0, 1000, 1000) == drive.command(1.0, *(limits[1] for limits in (drive.SPEED_CM_S, drive.FORCE_N)))
    for bad in (float("nan"), float("inf")):
        with pytest.raises(ValueError):
            drive.command(bad, 10, 40)
        with pytest.raises(ValueError):
            drive.command(0.5, 10, bad)


def test_turning_it_off_stops_moving_fingers(control, robot):
    started(control)
    robot.values.update(OBJ=0, POS=90)
    control.stop()
    assert robot.sets == ["SET POS 90 GTO 1"]


def test_it_is_not_moving_before_its_first_move(control, robot):
    robot.values.update(GTO=0, OBJ=0)   # as just after activation
    started(control)
    assert "still" in control.status()
    control.stop()
    assert robot.sets == []


def test_turning_it_off_keeps_a_grip(control, robot):
    started(control)
    robot.values.update(OBJ=2)
    control.stop()
    assert robot.sets == []


def test_a_robot_stop_stops_the_fingers_and_turns_it_off(control, robot):
    started(control)
    robot.values.update(OBJ=0, POS=90)
    robot.safety = "PROTECTIVE_STOP"
    until(lambda: control.link.ended is not None)
    assert robot.sets == ["SET POS 90 GTO 1"]
    control.tick(HOST, 1.0, 10, 40)
    assert control.link is None and "protective stop" in control.status()
    robot.safety = "NORMAL"
    control.tick(HOST, 0.0, 10, 40)
    assert robot.sets == ["SET POS 90 GTO 1"], "it must not come back by itself"


@pytest.mark.parametrize("values, words", [({"STA": 0}, "not activated"), ({"STA": None}, "no gripper")])
def test_a_gripper_that_is_not_ready_gets_no_command(control, robot, values, words):
    robot.values.update(values)
    control.start(HOST)
    until(lambda: control.link.ended is not None)
    control.tick(HOST, 1.0, 10, 40)
    assert words in control.status() and robot.sets == []


def test_no_robot_at_the_address(drive):
    control = drive.Control(lambda host: drive.Link(host, 1, 1))
    control.start(HOST)
    until(lambda: control.link.ended is not None)
    control.tick(HOST, 1.0, 10, 40)
    assert "No connection" in control.status()


def test_another_address_turns_it_off(control, robot):
    started(control)
    control.tick("localhost", 1.0, 10, 40)
    assert control.link is None and "address" in control.status() and robot.sets == []
