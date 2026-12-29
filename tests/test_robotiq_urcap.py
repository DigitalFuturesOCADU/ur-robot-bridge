"""The standalone gripper example in tools/robotiq-urcap, against the stand-in URCap."""

import importlib.util
from pathlib import Path

import pytest

from .test_gripper import FakeURCap

SCRIPT = Path(__file__).resolve().parent.parent / "tools" / "robotiq-urcap" / "robotiq_urcap.py"


def connect():
    spec = importlib.util.spec_from_file_location("robotiq_urcap", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    urcap = FakeURCap()
    urcap.start()
    return module.Gripper("127.0.0.1", urcap.port), urcap


def test_it_moves_reads_and_stops():
    gripper, urcap = connect()
    urcap.vars.update(OBJ=0)
    assert not gripper.state()["moving"], "OBJ is also 0 before the first move"
    gripper.move(1.0, speed=1000, force=1000)
    assert urcap.lines[-1] == "SET POS 255 SPE 81 FOR 67 GTO 1"
    assert gripper.state()["moving"]
    urcap.vars.update(POS=90)
    gripper.hold()
    assert urcap.lines[-1] == "SET POS 90 GTO 1"
    gripper.close()


def test_it_sends_no_move_until_the_gripper_is_activated():
    gripper, urcap = connect()
    urcap.vars.update(STA=0)
    with pytest.raises(OSError, match="not activated"):
        gripper.move(1.0)
    assert not any(line.startswith("SET") for line in urcap.lines)
    gripper.close()
