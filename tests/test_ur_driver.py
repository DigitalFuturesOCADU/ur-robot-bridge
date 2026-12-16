"""URDriver against stub ur_rtde modules. No robot, simulator or network."""

import sys
import types

import pytest

from ur_robot_bridge.driver.base import DriverError
from ur_robot_bridge.driver.ur import URDriver, watchdog_period


class StubControl:
    def __init__(self, host, frequency):
        self.host = host
        self.calls = []
        self.servo_result = True
        self.running = True

    def setWatchdog(self, hz):
        self.calls.append(("setWatchdog", hz))
        return True

    def isProgramRunning(self):
        return self.running

    def kickWatchdog(self):
        self.calls.append(("kickWatchdog",))
        return True

    def servoL(self, pose, speed, accel, dt, lookahead, gain):
        self.calls.append(("servoL", tuple(pose), dt, lookahead, gain))
        return self.servo_result

    def servoJ(self, q, speed, accel, dt, lookahead, gain):
        self.calls.append(("servoJ", tuple(q), dt, lookahead, gain))
        return self.servo_result

    def teachMode(self):
        self.calls.append(("teachMode",))
        return True

    def endTeachMode(self):
        self.calls.append(("endTeachMode",))
        return True

    def servoStop(self, decel):
        self.calls.append(("servoStop", decel))

    def stopScript(self):
        self.calls.append(("stopScript",))

    def reuploadScript(self):
        self.calls.append(("reuploadScript",))
        self.running = True
        return True

    def getTCPOffset(self):
        return [0.0, 0.0, 0.194, 0.0, 0.0, 0.0]

    def isConnected(self):
        return True

    def disconnect(self):
        self.calls.append(("disconnect",))


class StubReceive:
    def __init__(self, host, frequency):
        self.protective = False

    def isConnected(self):
        return True

    def getSafetyMode(self):
        return 3 if self.protective else 1

    def isProtectiveStopped(self):
        return self.protective

    def isEmergencyStopped(self):
        return False

    def getRobotMode(self):
        return 7

    def getTargetSpeedFraction(self):
        return 1.0

    def getActualTCPPose(self):
        return [0.0, -0.65, 0.475, 3.1416, 0.0, 0.0]

    def getActualQ(self):
        return [0.0] * 6

    def disconnect(self):
        pass


@pytest.fixture
def driver(monkeypatch):
    monkeypatch.setitem(sys.modules, "rtde_control", types.SimpleNamespace(RTDEControlInterface=StubControl))
    monkeypatch.setitem(sys.modules, "rtde_receive", types.SimpleNamespace(RTDEReceiveInterface=StubReceive))
    d = URDriver("127.0.0.1")
    d.connect()
    return d


def test_connect_sets_the_robot_side_watchdog(driver):
    assert ("setWatchdog", 1.0) in driver._control.calls


def test_watchdog_outlasts_the_slowest_stop():
    assert watchdog_period(0.25, 0.5) == 1.0
    assert watchdog_period(0.25, 0.1) == 5.0  # a gentler stop needs a longer wait
    assert watchdog_period(0.1, 1.0) == 1.0


def test_no_kicks_once_the_robot_ended_the_script(driver):
    driver._control.running = False
    driver.keepalive()
    assert ("kickWatchdog",) not in driver._control.calls


def test_state_maps_rtde_modes(driver):
    s = driver.state()
    assert s.connected and s.can_move
    assert s.robot_mode == "running" and s.safety_status == "normal"
    driver._receive.protective = True
    s = driver.state()
    assert s.protective_stop and not s.can_move and s.safety_status == "protective_stop"


def test_jogging_on_the_pendant_shows_as_lost_control(driver):
    driver._control.running = False  # jogging ends the control script
    assert not driver.state().has_control


def test_take_control_restarts_the_script_and_its_watchdog(driver):
    driver.take_control()
    assert ("reuploadScript",) not in driver._control.calls  # already running
    driver._control.running = False
    driver._control.calls.clear()
    driver.take_control()
    assert driver._control.calls == [("reuploadScript",), ("setWatchdog", 1.0)]
    assert driver.state().has_control


def test_servo_l_passes_timing_and_maps_refusal(driver):
    driver.servo_l((0.0, -0.65, 0.4, 3.1416, 0.0, 0.0), 0.004, 0.1, 300)
    assert driver._control.calls[-1] == ("servoL", (0.0, -0.65, 0.4, 3.1416, 0.0, 0.0), 0.004, 0.1, 300)
    driver._control.servo_result = False
    with pytest.raises(DriverError):
        driver.servo_l((0.0, -0.65, 0.4, 3.1416, 0.0, 0.0), 0.004, 0.1, 300)


def test_servo_j_passes_timing_and_counts_as_a_sign_of_life(driver):
    q = (-1.3, -1.7, -1.5, -1.4, 1.57, -2.9)
    driver.servo_j(q, 0.004, 0.1, 300)
    assert driver._control.calls[-1] == ("servoJ", q, 0.004, 0.1, 300)
    driver.keepalive()
    assert ("kickWatchdog",) not in driver._control.calls
    driver._control.servo_result = False
    with pytest.raises(DriverError):
        driver.servo_j(q, 0.004, 0.1, 300)


def test_freedrive_uses_teach_mode(driver):
    driver.freedrive(True)
    driver.freedrive(False)
    assert driver._control.calls[-2:] == [("teachMode",), ("endTeachMode",)]


def test_keepalive_kicks_only_in_periods_without_servo(driver):
    ctrl = driver._control
    driver.servo_l((0.0, -0.65, 0.4, 3.1416, 0.0, 0.0), 0.004, 0.1, 300)
    driver.keepalive()
    assert ("kickWatchdog",) not in ctrl.calls
    driver.keepalive()
    assert ctrl.calls[-1] == ("kickWatchdog",)


def test_stop_calls_never_raise_when_disconnected():
    d = URDriver("127.0.0.1")
    d.servo_stop(0.5)
    d.freedrive(False)
    d.stop_script()
    d.keepalive()
    d.disconnect()
    assert not d.state().connected
    with pytest.raises(DriverError):
        d.tcp_pose()


def test_connect_names_a_protective_stop(monkeypatch):
    class Stopped(StubReceive):
        def isProtectiveStopped(self):
            return True

    monkeypatch.setitem(sys.modules, "rtde_control", types.SimpleNamespace(RTDEControlInterface=StubControl))
    monkeypatch.setitem(sys.modules, "rtde_receive", types.SimpleNamespace(RTDEReceiveInterface=Stopped))
    d = URDriver("127.0.0.1")
    with pytest.raises(DriverError, match="protective stop"):
        d.connect()
    assert d._control is None


def test_connect_names_brakes_not_released(monkeypatch):
    class Idle(StubReceive):
        def getRobotMode(self):
            return 5

    monkeypatch.setitem(sys.modules, "rtde_control", types.SimpleNamespace(RTDEControlInterface=StubControl))
    monkeypatch.setitem(sys.modules, "rtde_receive", types.SimpleNamespace(RTDEReceiveInterface=Idle))
    with pytest.raises(DriverError, match="mode: idle"):
        URDriver("127.0.0.1").connect()
