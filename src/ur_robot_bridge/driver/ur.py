"""The UR driver, using ur_rtde. This is the only module that imports ur_rtde.

The same code drives URSim and a real arm. Which one is decided by the host in
the config. Motion methods here are called only by the motion gate.
"""

from __future__ import annotations

import logging
import time

from .base import DriverError, Joints6, Pose6, RobotState

log = logging.getLogger(__name__)

# RTDE robot_mode values.
ROBOT_MODES = {
    -1: "no_controller",
    0: "disconnected",
    1: "confirm_safety",
    2: "booting",
    3: "power_off",
    4: "power_on",
    5: "idle",
    6: "backdrive",
    7: "running",
    8: "updating_firmware",
}

# RTDE safety_mode values.
SAFETY_MODES = {
    1: "normal",
    2: "reduced",
    3: "protective_stop",
    4: "recovery",
    5: "safeguard_stop",
    6: "system_emergency_stop",
    7: "robot_emergency_stop",
    8: "violation",
    9: "fault",
    10: "validate_joint_id",
    11: "undefined",
    12: "automatic_mode_safeguard_stop",
    13: "system_three_position_enabling_stop",
}


def watchdog_period(max_speed: float, max_accel: float) -> float:
    """How long the robot waits without hearing from the bridge before it ends
    the control script, which stops the arm. Covers a frozen or killed bridge.

    The bridge's own messages do not reach the robot while servoStop brakes, so
    the period must be longer than the slowest stop, max_speed / max_accel.
    URSim showed a 0.5 s stop tripping a 0.5 s watchdog and passing a 1 s one.
    """
    return max(1.0, 2.0 * max_speed / max_accel)


class URDriver:
    def __init__(self, host: str, frequency: float = 500.0, watchdog_s: float = 1.0) -> None:
        self.host = host
        self.frequency = frequency
        self.watchdog_s = watchdog_s
        self._control = None
        self._receive = None
        self._sent_this_period = False

    # Connection

    def connect(self) -> None:
        try:
            import rtde_control
            import rtde_receive
        except ImportError as e:  # pragma: no cover - ur_rtde is a dependency
            raise DriverError(f"ur_rtde is not installed: {e}") from e
        log.info("Connecting to %s", self.host)
        try:
            self._receive = rtde_receive.RTDEReceiveInterface(self.host, self.frequency)
        except RuntimeError as e:
            self.disconnect()
            raise DriverError(
                f"Could not reach the robot at {self.host}: {e}. Check the address, the network "
                "cable, and that the safety configuration is confirmed on the pendant."
            ) from e
        problem = self._not_ready_reason()
        if problem:
            self.disconnect()
            raise DriverError(problem)
        try:
            self._control = rtde_control.RTDEControlInterface(self.host, self.frequency)
            if not self._control.setWatchdog(1.0 / self.watchdog_s):
                raise RuntimeError("the robot refused the communication watchdog")
        except RuntimeError as e:
            self.disconnect()
            raise DriverError(
                f"Could not connect to the robot at {self.host}: {e}. Check that it is powered on, "
                "brakes are released, the safety configuration is confirmed, and no other program "
                "is controlling it."
            ) from e

    def _not_ready_reason(self) -> str:
        r = self._receive
        if r.isEmergencyStopped():
            return "The robot is in an emergency stop. Release it and reset on the teach pendant, then start the bridge again."
        if r.isProtectiveStopped():
            return "The robot is in a protective stop. Clear it on the teach pendant, then start the bridge again."
        mode = ROBOT_MODES.get(r.getRobotMode(), "unknown")
        if mode != "running":
            return f"The robot is not ready (mode: {mode}). Power it on and release the brakes on the teach pendant."
        return ""

    def disconnect(self) -> None:
        for iface in (self._control, self._receive):
            if iface is None:
                continue
            try:
                iface.disconnect()
            except Exception as e:
                log.debug("Disconnect failed: %s", e)
        self._control = None
        self._receive = None

    # State

    def state(self) -> RobotState:
        r = self._receive
        if r is None or self._control is None:
            return RobotState(connected=False, robot_mode="disconnected")
        try:
            connected = bool(r.isConnected() and self._control.isConnected())
            if not connected:
                return RobotState(connected=False, robot_mode="disconnected")
            safety = SAFETY_MODES.get(r.getSafetyMode(), "unknown")
            return RobotState(
                connected=True,
                protective_stop=bool(r.isProtectiveStopped()),
                emergency_stop=bool(r.isEmergencyStopped()),
                robot_mode=ROBOT_MODES.get(r.getRobotMode(), "unknown"),
                safety_status=safety,
                has_control=bool(self._control.isProgramRunning()),
                speed_fraction=float(r.getTargetSpeedFraction()),
            )
        except RuntimeError:
            return RobotState(connected=False, robot_mode="disconnected")

    def tcp_pose(self) -> Pose6:
        return tuple(self._recv().getActualTCPPose())  # type: ignore[return-value]

    def joint_positions(self) -> Joints6:
        return tuple(self._recv().getActualQ())  # type: ignore[return-value]

    def tcp_offset(self) -> Pose6:
        return tuple(self._ctrl().getTCPOffset())  # type: ignore[return-value]

    # Motion. Called only by the motion gate.

    def servo_l(self, pose: Pose6, dt: float, lookahead: float, gain: float) -> None:
        # servoL takes speed and acceleration arguments that it does not use.
        try:
            ok = self._ctrl().servoL(list(pose), 0.0, 0.0, dt, lookahead, gain)
            self._sent_this_period = True
        except RuntimeError as e:
            raise DriverError(str(e)) from e
        if ok is False:
            raise DriverError("servoL was refused by the robot")

    def servo_j(self, q: Joints6, dt: float, lookahead: float, gain: float) -> None:
        # servoJ takes speed and acceleration arguments that it does not use.
        try:
            ok = self._ctrl().servoJ(list(q), 0.0, 0.0, dt, lookahead, gain)
            self._sent_this_period = True
        except RuntimeError as e:
            raise DriverError(str(e)) from e
        if ok is False:
            raise DriverError("servoJ was refused by the robot")

    def freedrive(self, on: bool) -> None:
        if on:
            try:
                ok = self._ctrl().teachMode()
            except RuntimeError as e:
                raise DriverError(str(e)) from e
            if ok is False:
                raise DriverError("The robot refused freedrive")
            return
        if self._control is None:
            return
        try:
            self._control.endTeachMode()
        except Exception as e:
            log.warning("endTeachMode failed: %s", e)

    def servo_stop(self, decel: float) -> None:
        if self._control is None:
            return
        try:
            self._control.servoStop(decel)
        except Exception as e:
            log.warning("servoStop failed: %s", e)

    def stop_script(self) -> None:
        if self._control is None:
            return
        try:
            self._control.stopScript()
        except Exception as e:
            log.warning("stopScript failed: %s", e)

    def take_control(self) -> None:
        control = self._ctrl()
        try:
            if control.isProgramRunning():
                return
            log.info("Starting the control script again")
            if not control.reuploadScript():
                raise RuntimeError("the robot did not start the control script")
            # The script takes a moment to start running. The arm is stopped
            # while this waits, so holding up the servo loop does no harm.
            end = time.monotonic() + 2.0
            while not control.isProgramRunning() and time.monotonic() < end:
                time.sleep(0.02)
            if not control.setWatchdog(1.0 / self.watchdog_s):
                raise RuntimeError("the robot refused the communication watchdog")
        except RuntimeError as e:
            raise DriverError(f"Could not take control back from the pendant: {e}") from e
        if not control.isProgramRunning():
            raise DriverError("Could not take control back from the pendant. Is a program running there?")

    def keepalive(self) -> None:
        # servoL already counts as a sign of life, so only kick when idle.
        if self._sent_this_period:
            self._sent_this_period = False
            return
        if self._control is None:
            return
        try:
            if not self._control.isProgramRunning():
                return  # stopped by the robot. Nothing to keep alive
            self._control.kickWatchdog()
        except Exception as e:
            log.debug("kickWatchdog failed: %s", e)

    def _ctrl(self):
        if self._control is None:
            raise DriverError("Not connected")
        return self._control

    def _recv(self):
        if self._receive is None:
            raise DriverError("Not connected")
        return self._receive
