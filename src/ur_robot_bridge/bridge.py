"""The bridge core: one driver, one motion gate, the modes, and the servo loop.

Message servers run on an asyncio thread and the servo loop on its own thread.
Both reach the modes and the gate only through Bridge methods, which hold one
lock, so the two threads never interleave inside a motion step. Clip
preparation runs on a worker thread and takes the same lock.

Modes: follow (targets from senders), clip playback, and recording. Only one
moves the arm at a time.
"""

from __future__ import annotations

import collections
import logging
import math
import threading
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from .clips import ClipError, ClipStore, check_name
from . import kinematics, units
from .config import Config
from .driver.base import DriverError, RobotDriver
from .limits import (
    PENDANT_TOOK_CONTROL,
    GripperGate,
    MotionGate,
    MotionRefused,
    TargetCheck,
    Verdict,
    Workspace,
    object_problem,
)
from .gripper import GripperDevice, describe
from .look import LookSetting, look_pose
from .messages import (
    ClipPlay,
    ClipStop,
    Gripper,
    Look,
    LookAxis,
    WorkspaceReset,
    WorkspaceSet,
    Message,
    MessageError,
    Move,
    Pose,
    Resume,
    Stop,
    Target,
    WorkspaceQuery,
    gripper_message,
    parse_command,
    state_message,
    status_message,
    workspace_message,
)
from .modes.clips import ClipPlayer, Recorder, clip_from_recording, pose_clip, preview_clip
from .modes.follow import TURN_NOTICE, FollowMode, FollowState
from .rotation import Quat, conj, matrix, mul, quat_from_rotvec, rotate, tool_angles, tool_orientation
from .vec import Vec3

log = logging.getLogger(__name__)

REPEAT_STATUS_AFTER_S = 1.0

# How many recent messages the window lists.
RECENT_MESSAGES = 10
# After the bridge stalls, streamed targets are dropped this long, while the
# ones that queued up during the stall are read and thrown away.
STALL_HOLD_S = 0.5

# Wrist 3 turns from -360° to 360°. Starting beyond this, a session of turning
# the tool can wind it to the limit.
WRIST3_WARN_DEG = 180.0


LISTEN = {"laptop": "this laptop", "phones": "phones"}


class Bridge:
    def __init__(
        self,
        config: Config,
        driver: RobotDriver,
        clock: Callable[[], float] = time.monotonic,
        gripper: GripperDevice | None = None,
    ) -> None:
        self.config = config
        self._driver = driver
        self._clock = clock
        self._lock = threading.RLock()
        self.gate = MotionGate(driver, config)
        self.gripper = GripperGate(gripper, config.gripper) if gripper is not None else None
        self._was_halted = False
        self._ticks = 0
        self._pendant_ticks = 0
        self.follow = FollowMode(self.gate, config)
        # Which tool axis looks, and the held object along it. Resets to the
        # config when the bridge starts.
        self.look_setting = LookSetting(config.look.axis, config.look.object_length)
        self.gate.set_object(self._object_offset(self.look_setting))
        self._last_look: dict[str, Any] | None = None
        # The working area set at the window. Senders can make it smaller, and
        # /workspace/reset from a sender comes back to this, not past it.
        self._window_area: tuple[Vec3, Vec3] = (self.gate.full_box.min, self.gate.full_box.max)
        self.store = ClipStore(config.clips.folder)
        self.recorder = Recorder(self.gate, config, self.store)
        self.player = ClipPlayer(self.gate, config, self.store, self._lock, self._event)
        self._events: collections.deque[str] = collections.deque(maxlen=50)
        self._start_warnings: list[str] = []
        # The last messages received and what the bridge did with each, for the window.
        self._recent: collections.deque[dict[str, Any]] = collections.deque(maxlen=RECENT_MESSAGES)
        self._loop: ServoLoop | None = None
        # When the servo loop last ran, to notice when the whole bridge stalled.
        self._last_tick: float | None = None
        self._stream_held_until = float("-inf")
        self._status = _StatusTracker(clock)
        self.messages_in = 0
        self.listening = "laptop"  # or "phones"
        self.message_errors = 0

    # Lifecycle

    @property
    def is_fake(self) -> bool:
        return self._driver.__class__.__name__ == "FakeDriver"

    @property
    def robot_kind(self) -> str:
        """"fake", "sim" for URSim on this computer, or "real", which is anything else."""
        return "fake" if self.is_fake else "sim" if self.config.robot.is_local_sim else "real"

    def start(self, *, run_loop: bool = True) -> None:
        """Connect to the robot and start the servo loop."""
        with self._lock:
            self.gate.connect()
            self._check_wrist3()
        if self.gripper is not None:
            self.gripper.device.start()
        if run_loop:
            self._loop = ServoLoop(self, self.config.servo.dt)
            self._loop.start()

    def _check_wrist3(self) -> None:
        """Warn when wrist 3 starts far from 0. Turning the tool can then wind it
        to its joint limit (a protective stop) within a session or two."""
        try:
            wrist3 = math.degrees(self.gate.actual_joints()[5])
        except Exception:
            return
        if abs(wrist3) > WRIST3_WARN_DEG:
            text = (
                f"Wrist 3 is at {wrist3:.0f}°. Turn it back toward 0° on the pendant before driving, "
                "or turning the tool may reach its joint limit."
            )
            self._start_warnings.append(text)
            self._event(text)

    def add_start_note(self, text: str) -> None:
        """Something people should know from the start, shown with the config warnings."""
        self._start_warnings.append(text)
        self._event(text)

    def shutdown(self) -> None:
        """Stop motion first, then the servo loop, then disconnect."""
        with self._lock:
            self._stop_all("Bridge shutting down")
        if self._loop is not None:
            self._loop.stop()
            self._loop = None
        with self._lock:
            self.gate.shutdown()
        if self.gripper is not None:
            self.gripper.device.close()

    # Messages

    def handle(self, msg: Message, *, source: str = "sender") -> Message | None:
        """Act on one incoming message. Returns a reply for the sender, or None.

        Each message and what happened to it is kept for the window's list of
        recent messages. source is "sender" for a program on this laptop,
        "phone" for the room, or "window".
        """
        self.messages_in += 1
        try:
            cmd = parse_command(msg)
        except MessageError as e:
            self.message_errors += 1
            reply = status_message(f"Error: {e}")
            self._note(msg, str(reply.args[0]), source)
            return reply
        reply, result = self._dispatch(cmd, source)
        if result is None:
            result = str(reply.args[0]) if reply is not None else "Done"
        self._note(msg, result, source)
        return reply

    def _note(self, msg: Message, result: str, source: str) -> None:
        """Keep a message for the window. A stream of /target or /look collapses into one row."""
        now = self._clock()
        args = [round(a, 2) if isinstance(a, float) else a for a in msg.args][:8]
        with self._lock:
            last = self._recent[-1] if self._recent else None
            if last and msg.address in STREAMED and last["address"] == msg.address and last["source"] == source:
                last.update(args=args, result=result, t=now, count=last["count"] + 1)
                return
            self._recent.append({"address": msg.address, "args": args, "result": result, "t": now, "count": 1, "source": source})

    def _dispatch(self, cmd, source: str) -> tuple[Message | None, str | None]:
        """Act on a parsed message. Returns the reply and, when it differs, what happened."""
        with self._lock:
            # Checked under the lock, so nothing slips through as the switch is thrown.
            if not self._listening_to(source) and not isinstance(cmd, (Stop, WorkspaceQuery)):
                text = f"Ignored: listening to {LISTEN[self.listening]}"
                return (None if isinstance(cmd, (Target, Look)) else status_message(text)), text
            match cmd:
                case Target(point, angles):
                    if self._stream_held():
                        self.follow.stats.ignored += 1
                        return None, STALL_DROPPED
                    if self.player.active or self._freedrive_recording():
                        self.follow.stats.ignored += 1  # another mode has the arm
                        return None, "Ignored while a clip plays or a recording by hand is on"
                    check = self.follow.on_target(point, self._clock(), angles)
                    if self.follow.turn_notice:
                        self._event(self.follow.turn_notice)
                        self.follow.turn_notice = None
                    return None, _target_result(check, self.follow.last_angles)
                case Look(point, distance, roll):
                    if self._stream_held():
                        self.follow.stats.ignored += 1
                        return None, STALL_DROPPED
                    if self.player.active or self._freedrive_recording():
                        self.follow.stats.ignored += 1
                        return None, "Ignored while a clip plays or a recording by hand is on"
                    return None, self._look(point, distance, roll)
                case WorkspaceSet(a, b):
                    ok, text = self._set_area(a, b, by_window=False)
                    reply = workspace_message(self.gate.workspace.min, self.gate.workspace.max) if ok else status_message(text)
                    return reply, text
                case WorkspaceReset():
                    ok, text = self._set_area(*self._window_area, by_window=False)
                    reply = workspace_message(self.gate.workspace.min, self.gate.workspace.max) if ok else status_message(text)
                    return reply, text
                case LookAxis(axis, length):
                    return status_message(self._set_look_axis(axis, length)), None
                case WorkspaceQuery():
                    return workspace_message(self.gate.workspace.min, self.gate.workspace.max), "Sent the box"
                case Stop():
                    self._stop_all("Stop message", by_sender=True)
                    if self.gate.sender_can_resume:
                        return status_message("Stopped. Send /resume to continue."), None
                    return status_message("Stopped. Resume at the window to continue."), None
                case Resume():
                    return self._resume(by_sender=True), None
                case ClipStop():
                    if self.player.stop("Clip stopped"):
                        return status_message("Clip stopped"), None
                    return status_message("No clip is playing"), None
                case ClipPlay(name, speed):
                    return self._play(name, speed, pose_only=False), None
                case Move(point, angles, speed):
                    if self.player.active:
                        return status_message("Error: a clip is playing. Send /clip/stop, then /move"), None
                    if self._freedrive_recording():
                        return status_message("Error: recording by hand. Save or discard the recording first"), None
                    ok, text = self.follow.on_move(point, self._clock(), angles, speed)
                    if self.follow.turn_notice:
                        self._event(self.follow.turn_notice)
                        self.follow.turn_notice = None
                    return status_message(text if ok else f"Cannot move: {text}"), None
                case Pose(name, speed):
                    approach = None if speed is None else speed * self.config.limits.max_speed
                    return self._play(name, 1.0, pose_only=True, approach_speed=approach), None
                case Gripper(closed, speed, force):
                    return self._gripper_move(closed, speed, force, from_window=False), None
        return None, None

    def stop(self, reason: str = "Stop button") -> None:
        with self._lock:
            self._stop_all(reason)

    def listen_to(self, who: str) -> str:
        """Choose who the bridge listens to, "laptop" or "phones". From the window.
        The other side's messages are ignored, except /stop. The arm stops first."""
        if who not in LISTEN:
            raise ValueError(f"listen to one of {', '.join(LISTEN)}")
        with self._lock:
            if who != self.listening:
                self.listening = who
                self.halt(f"Listening to {LISTEN[who]}")
        return f"Listening to {LISTEN[who]}"

    def _listening_to(self, source: str) -> bool:
        return source == "window" or (source == "phone") == (self.listening == "phones")

    def halt(self, reason: str) -> None:
        """Stop whatever is moving the arm or gripper, without latching.
        For a sender that went away. The next message can move the arm again."""
        with self._lock:
            if self.follow.state.moving:
                self.follow.pause(reason)
            if self.player.active:
                self.player.stop(reason)
            if self.gripper is not None:
                self.gripper.hold()
            self._event(reason)

    def _stop_all(self, reason: str, *, by_sender: bool = False) -> None:
        """Stop and latch, whatever is moving the arm. Freedrive ends too.
        A gripper move in progress stops where it is, keeping any grip.
        Only a stop a sender asked for (by_sender) can be cleared by a sender."""
        self.follow.stop(reason, by_sender=by_sender)
        if self.gripper is not None:
            self.gripper.hold()
        self.player.cancel()
        if self.recorder.active:
            self.recorder.discard()
            self._event("Recording discarded")

    # Clips

    def play(self, name: str, speed: float = 1.0) -> str:
        with self._lock:
            reply = self._play(name, speed, pose_only=False)
        return reply.args[0]  # type: ignore[return-value]

    def preview(self, name: str, speed: float = 1.0) -> dict[str, Any]:
        """What Play would do from where the arm is now. Moves nothing. Slow: call off the event loop.

        Works while stopped, since looking first is most use then. Raises
        ClipError where Play would refuse.
        """
        if not 0.0 < speed <= 1.0:
            raise ClipError("Speed must be above 0 and at most 1")
        clip = self.store.load(check_name(name))
        with self._lock:
            if self.player.active or self.follow.state.moving or self.recorder.active:
                raise ClipError("The arm is moving or recording. Preview once it is still")
            here = self.gate.actual_joints()
        return preview_clip(self.gate, self.config, clip, here, speed)

    def stop_clip(self) -> str:
        with self._lock:
            return "Clip stopped" if self.player.stop("Clip stopped") else "No clip is playing"

    def _play(self, name: str, speed: float, *, pose_only: bool, approach_speed: float | None = None) -> Message:
        if self.recorder.active:
            return status_message("Error: recording. Save or discard the recording first")
        if not 0.0 < speed <= 1.0:
            return status_message("Error: speed must be above 0 and at most 1")
        try:
            name = check_name(name)
            if not self.store.exists(name):
                self.store.load(name)  # raises, naming the saved clips
            if self.player.active:
                self.player.stop("Another clip started")
            self.follow.release()
            return status_message(self.player.play(name, speed, pose_only=pose_only, approach_speed=approach_speed))
        except ClipError as e:
            return status_message(f"Error: {e}")

    def record(self, name: str, *, freedrive: bool, replace: bool = False) -> str:
        """Start recording. Raises ClipError with a reason if it cannot."""
        with self._lock:
            if self.gate.latched:
                raise ClipError(f"Stopped: {self.gate.latch_reason} Resume first.")
            if self.player.active:
                raise ClipError("A clip is playing. Stop it first.")
            if freedrive and self.follow.state.moving:
                raise ClipError("The arm is following targets. Stop sending them and wait for it to stop.")
            text = self.recorder.start(name, freedrive=freedrive, replace=replace)
        self._event(text)
        return text

    def save_recording(self) -> str:
        """End the recording, then trim, check and save it. Slow: call off the event loop."""
        with self._lock:
            rec = self.recorder.take()
        try:
            clip = clip_from_recording(rec, self.config)
            self.store.save(clip, replace=rec.replace)
        except ClipError as e:
            self._event(f"Error: {e}")
            raise
        text = f'Saved "{clip.name}", {clip.seconds:.1f} s'
        log.info("%s to %s", text, self.store.folder)
        self._event(text)
        return text

    def discard_recording(self) -> str:
        with self._lock:
            if not self.recorder.active:
                return "Nothing is being recorded"
            self.recorder.discard()
        self._event("Recording discarded")
        return "Recording discarded"

    def save_pose(self, name: str, *, replace: bool = False) -> str:
        """Save where the arm is now as a named pose."""
        with self._lock:
            q = self.gate.actual_joints()
            pose = self.gate.actual_pose()
        clip = pose_clip(name, q, pose, self.config)  # type: ignore[arg-type]
        self.store.save(clip, replace=replace)
        text = f'Saved pose "{clip.name}"'
        yaw, tilt_x, tilt_y = tool_angles(quat_from_rotvec(self.config.tool.orientation), quat_from_rotvec(tuple(pose[3:])))
        lim = self.config.limits
        if abs(yaw) > lim.max_yaw + 1e-3 or max(abs(tilt_x), abs(tilt_y)) > lim.max_tilt + 1e-3:
            text += (
                f". The tool is at yaw {math.degrees(yaw):.0f}° tilt {math.degrees(tilt_x):.0f}°, {math.degrees(tilt_y):.0f}°, "
                f"past the /target limits of {math.degrees(lim.max_yaw):.0f}° and {math.degrees(lim.max_tilt):.0f}°. "
                "The pose plays as saved, but the next /target turns the tool back within them"
            )
        self._event(text)
        return text

    def _freedrive_recording(self) -> bool:
        rec = self.recorder.current
        return rec is not None and rec.freedrive

    def _event(self, text: str) -> None:
        """A status line for senders and the log. Safe from any thread."""
        self._events.append(text)
        (log.warning if text.startswith("Error") else log.info)("%s", text)

    def resume(self) -> Message:
        """Resume from the window, which can clear any stop."""
        with self._lock:
            return self._resume()

    def tune_filter(self, min_cutoff: float, beta: float) -> None:
        """Change the target filter while running. Not saved to the config.

        The filter only smooths targets. Every setpoint still passes the limits.
        """
        for name, value, lo, hi in (("min_cutoff", min_cutoff, *FILTER_RANGES["min_cutoff"]), ("beta", beta, *FILTER_RANGES["beta"])):
            if not isinstance(value, (int, float)) or isinstance(value, bool) or not lo <= value <= hi:
                raise ValueError(f"{name} must be a number from {lo} to {hi}")
        with self._lock:
            self.follow.filter.tune(float(min_cutoff), float(beta))
        log.info("Filter set to min_cutoff %.3g, beta %.3g", min_cutoff, beta)

    def _resume(self, *, by_sender: bool = False) -> Message:
        try:
            self.follow.resume(by_sender=by_sender)
        except MotionRefused as e:
            return status_message(f"Cannot resume: {e}")
        return status_message("Resumed")

    # Servo loop

    def tick(self) -> None:
        with self._lock:
            now = self._clock()
            self._check_stall(now)
            self._last_tick = now
            self.follow.tick(now)
            if self.follow.move_event:
                self._event(self.follow.move_event)
                self.follow.move_event = None
            self.player.tick()
            self.recorder.tick()
            self.gate.keepalive()
            self._watch_for_the_pendant()
            if self.gripper is not None:
                self._hold_gripper_when_the_arm_halts()

    def _check_stall(self, now: float) -> None:
        """Notice when the servo loop has not run for longer than the watchdog
        timeout, which happens when the computer is overloaded or the process
        was frozen. Messages queue up meanwhile and arrive in a burst after, so
        a stream is paused and the targets that queued up are dropped. Checked
        from both threads, since either may run first after the stall."""
        if self._last_tick is None:
            return
        gap = now - self._last_tick
        if gap <= self.config.limits.watchdog_s:
            return
        self._last_tick = now  # said once per stall
        self._stream_held_until = now + STALL_HOLD_S
        text = f"The bridge stalled for {gap:.1f} s, so targets sent meanwhile were dropped"
        if self.follow.state in (FollowState.APPROACH, FollowState.FOLLOW):
            self.follow.pause(text)  # reported as Paused with this reason
        else:
            self._event(text)

    def _stream_held(self) -> bool:
        now = self._clock()
        self._check_stall(now)
        return now < self._stream_held_until

    def _watch_for_the_pendant(self) -> None:
        """Jogging or running a program on the pendant ends the bridge's control
        script, even while the bridge is idle. Stop and say so, about 10 times a
        second, so the next message is not refused for a reason nobody can see."""
        self._pendant_ticks += 1
        if self._pendant_ticks % 25:
            return
        try:
            robot = self._driver.state()
        except Exception:
            return
        if robot.connected and not robot.has_control and self.gate.latch_reason != PENDANT_TOOK_CONTROL:
            self._stop_all(PENDANT_TOOK_CONTROL)  # the status tracker reports the stop

    def _hold_gripper_when_the_arm_halts(self) -> None:
        """The gate latches by itself while moving. A protective stop or lost
        connection while idle is seen here, about 25 times a second."""
        self._ticks += 1
        halted = self.gate.latched
        if not halted and self._ticks % 10 == 0:
            try:
                halted = not self._driver.state().can_move
            except Exception:
                halted = True
        elif not halted:
            halted = self._was_halted
        if halted and not self._was_halted:
            self.gripper.hold()  # type: ignore[union-attr]
        self._was_halted = halted

    # Gripper

    def gripper_move(self, closed: float, speed: float = 1.0, force: float = 1.0) -> str:
        """From the window. Works while the arm is stopped, so a grip can be released."""
        with self._lock:
            reply = self._gripper_move(closed, speed, force, from_window=True)
        return str(reply.args[0])

    def gripper_activate(self) -> str:
        if self.gripper is None:
            return "Error: no gripper is set up for this arm"
        self.gripper.activate()
        self._event("Activating the gripper")
        return "Activating the gripper"

    def _gripper_move(self, closed: float, speed: float, force: float, *, from_window: bool) -> Message:
        if self.gripper is None:
            return status_message("Error: no gripper is set up for this arm. See [gripper] in the config.")
        if self.gate.latched and not from_window:
            return status_message("Gripper message ignored while stopped. Send /resume to continue.")
        state = self.gripper.device.state()
        if not (state.found and state.active):
            return status_message(f"Gripper not ready: {describe(state)}")
        try:
            move = self.gripper.move(closed, speed, force)
        except MotionRefused as e:
            return status_message(f"Error: {e}")
        return status_message(f"Gripper to {move.closed:.2f} at {units.cm(move.speed):.0f} cm/s, {move.force:.0f} N")

    def gripper_state_message(self) -> Message | None:
        if self.gripper is None:
            return None
        s = self.gripper.device.state()
        if not s.found:
            return None
        return gripper_message(s.closed, s.holding, s.moving, s.active and not s.fault)

    def fault(self, error: BaseException) -> None:
        """Something failed in the servo loop. Stop first, then report."""
        with self._lock:
            self._stop_all(f"Internal error: {error}")
        log.exception("Servo loop error, motion stopped", exc_info=error)

    # State out

    def snapshot(self) -> dict[str, Any]:
        saved = [dict(i) for i in self.store.list()]  # reads files when the folder changes, so outside the lock
        base = quat_from_rotvec(self.config.tool.orientation)
        for item in saved:
            end = item.get("end")
            if end:  # where it ends, as the window shows it and as a /move would say it
                item["angles"] = [round(v, 4) for v in tool_angles(base, quat_from_rotvec(tuple(end[3:])))]
        with self._lock:
            robot = self._driver.state()
            position = None
            pose = None
            arm = None
            angles = None
            axes = None
            flange_axes = None
            if robot.connected:
                try:
                    pose = self.gate.actual_pose()
                    position = tuple(pose[:3])
                    base = quat_from_rotvec(self.config.tool.orientation)
                    here = quat_from_rotvec(tuple(pose[3:]))
                    angles = [round(v, 4) for v in tool_angles(base, here)]
                    axes = _axes(here)
                    # The TCP may be turned from the flange, which is where the gripper is bolted on.
                    flange_axes = _axes(mul(here, conj(quat_from_rotvec(self.config.tool.tcp_offset[3:]))))
                    q = self.gate.actual_joints()
                    arm = [[round(v, 4) for v in p] for p in kinematics.chain(q, self.config.tool.tcp_offset)]
                except Exception:
                    pass
            stats = self.follow.stats
            loop = self._loop
            return {
                "robot": {
                    "name": self.config.robot.name,
                    "target": self.config.robot.target,
                    "address": self.config.robot.address,
                    "fake": self.is_fake,
                    "connected": robot.connected,
                    "robot_mode": robot.robot_mode,
                    "safety_status": robot.safety_status,
                    "has_control": robot.has_control,
                    "speed_fraction": round(robot.speed_fraction, 3),
                },
                "mode": self.mode,
                "listening": self.listening,
                "status_text": self._status_text(),
                "busy": self.follow.state in (FollowState.APPROACH, FollowState.MOVE) or self.player.active,
                "move": self._move_info(),
                "workspace": {
                    # The working area. full is the config's box, which it can only be or lie inside.
                    "min": list(self.gate.workspace.min),
                    "max": list(self.gate.workspace.max),
                    "full": {"min": list(self.gate.full_box.min), "max": list(self.gate.full_box.max)},
                    "is_full": self.gate.workspace.holds(self.gate.full_box),
                    "table_z": self.config.limits.table_z,
                },
                "position": position,
                "pose": pose,
                "angles": angles,
                "axes": axes,
                "flange_axes": flange_axes,
                "table": self._table_info(),
                "gripper_model": self._gripper_model(),
                "angle_limits": {"yaw": self.config.limits.max_yaw, "tilt": self.config.limits.max_tilt},
                "arm": arm,
                "gripper": self._gripper_info(),
                "target": self._target_info(),
                "look": self._look_info(),
                "latched": self.gate.latched,
                "latch_reason": self.gate.latch_reason,
                "sender_can_resume": self.gate.sender_can_resume,
                "stop_count": self.gate.stop_count,
                "last_stop_reason": self.gate.last_stop_reason,
                "targets": {
                    "accepted": stats.accepted,
                    "moves": stats.moves,
                    "rejected": stats.rejected,
                    "clamped": stats.clamped,
                    "ignored": stats.ignored,
                    "last_reject_reason": stats.last_reject_reason,
                },
                "messages": {"received": self.messages_in, "errors": self.message_errors},
                "recent": [
                    {**{k: v for k, v in r.items() if k != "t"}, "age": round(max(0.0, self._clock() - r["t"]), 1)}
                    for r in reversed(self._recent)
                ],
                "servo": {
                    "rate_hz": self.config.servo.rate_hz,
                    "late_ticks": loop.late_ticks if loop else 0,
                    "running": bool(loop and loop.is_alive()),
                },
                "filter": dict(zip(("min_cutoff", "beta", "d_cutoff"), self.follow.filter.settings)),
                "warnings": list(self.config.warnings) + self._start_warnings,
                "clips": {
                    "folder": str(self.store.folder),
                    "saved": saved,
                    "playing": self.player.status(),
                    "recording": self.recorder.status(),
                },
            }

    def _table_info(self) -> dict[str, Any]:
        """The work surface, centred on the base, for drawing."""
        (x, y), z = self.config.table.size, self.config.limits.table_z
        return {"min": [-x / 2, -y / 2, z], "max": [x / 2, y / 2, z], "hole": self.config.table.hole}

    def _gripper_model(self) -> str | None:
        """The gripper to draw on the arm. None for a real arm with no gripper set, which may hold anything."""
        if self.gripper is None and self.config.robot.target == "robot":
            return None
        return self.config.gripper.model

    def _gripper_info(self) -> dict[str, Any] | None:
        if self.gripper is None:
            return None
        s = self.gripper.device.state()
        cfg = self.config.gripper
        return {
            "model": cfg.model,
            "connected": s.connected,
            "found": s.found,
            "active": s.active,
            "moving": s.moving,
            "holding": s.holding,
            "closed": round(s.closed, 3),
            "requested": round(s.requested, 3),
            "fault": s.fault,
            "text": describe(s),
            "max_speed": cfg.max_speed,
            "max_force": cfg.max_force,
        }

    def _move_info(self) -> dict[str, Any] | None:
        """A move in progress, start and end, for drawing its straight line."""
        start, goal = self.follow.move_from, self.follow.goal
        if self.follow.state is not FollowState.MOVE or start is None or goal is None:
            return None
        return {"from": [round(v, 4) for v in start], "to": [round(v, 4) for v in goal], "speed": round(self.follow.move_speed, 4)}

    # The working area

    def set_working_area(self, a: Vec3, b: Vec3, *, by_window: bool) -> tuple[bool, str]:
        """Set the working area from two corners in metres. Only the window may widen past its own area."""
        ok, text = self._set_area(a, b, by_window=by_window)
        if by_window:
            args = [round(units.cm(v), 2) for v in (*a, *b)]
            self._note(Message("/workspace/set", args), text, "window")
        return ok, text

    def reset_working_area(self, *, by_window: bool) -> tuple[bool, str]:
        """The full box, from the window. A sender's reset comes back to the window's area."""
        full = (self.gate.full_box.min, self.gate.full_box.max)
        ok, text = self._set_area(*(full if by_window else self._window_area), by_window=by_window)
        if by_window:
            self._note(Message("/workspace/reset", ()), text, "window")
        return ok, text

    def _set_area(self, a: Vec3, b: Vec3, *, by_window: bool) -> tuple[bool, str]:
        with self._lock:
            lo = tuple(min(p, q) for p, q in zip(a, b))
            hi = tuple(max(p, q) for p, q in zip(a, b))
            full = (self.gate.full_box.min, self.gate.full_box.max)
            limit = full if by_window else self._window_area
            held_lo = tuple(max(v, m) for v, m in zip(lo, limit[0]))
            held_hi = tuple(min(v, m) for v, m in zip(hi, limit[1]))
            notes = []
            if held_lo != lo or held_hi != hi:
                notes.append("held to the full box" if limit == full else "held to the area set in the window")
            if any(h - l < MIN_AREA_SIDE - 1e-9 for l, h in zip(held_lo, held_hi)):
                return False, (
                    f"Cannot set the working area: it must be at least {units.cm(MIN_AREA_SIDE):.0f} cm on each side "
                    f"inside the box, from {_cm_point(limit[0])} to {_cm_point(limit[1])} cm"
                )
            if self.follow.state.moving or self.player.active or self.recorder.current is not None:
                return False, "Cannot set the working area while the arm moves or records. Stop or wait, then send it again"
            area = Workspace(held_lo, held_hi)
            try:
                pose = self.gate.actual_pose()
            except DriverError:
                pose = None
            if pose is not None:
                here = quat_from_rotvec(tuple(pose[3:]))
                if not area.contains(pose[:3], tol=1e-3):
                    return False, (
                        f"Cannot set the working area: the tool is at {_cm_point(pose[:3])} cm, outside it. "
                        "Move the tool inside first"
                    )
                if object_problem(area, tuple(pose[:3]), here, self.gate.object_offset, tol=1e-3):
                    return False, "Cannot set the working area: the held object's end would be outside it. Move the tool first"
            self.gate.set_working_area(held_lo, held_hi)
            if by_window:
                self._window_area = (held_lo, held_hi)
            text = "Working area is the full box" if self.gate.workspace.holds(self.gate.full_box) else (
                f"Working area from {_cm_point(held_lo)} to {_cm_point(held_hi)} cm"
            )
            text += "".join(f", {n}" for n in notes)
            self._event(text)
            return True, text

    # Looking

    @staticmethod
    def _object_offset(setting: LookSetting) -> tuple[float, float, float]:
        return tuple(v * setting.length for v in setting.vector)  # type: ignore[return-value]

    def _look(self, point, distance: float, roll: float) -> str:
        """Work out the tool pose for a look point, then follow it like a target."""
        now = self._clock()
        pose = look_pose(
            point,
            distance,
            roll,
            rest=quat_from_rotvec(self.config.tool.orientation),
            pivot=(0.0, 0.0, self.config.look.pivot_height),
            setting=self.look_setting,
            limits=self.config.limits,
            workspace=self.gate.workspace,
            full_box=self.gate.full_box,
            base_joint=(self.gate.servo_joints_now() or self._driver.joint_positions())[0],
            tcp=self.config.tool.tcp_offset,
        )
        self._last_look = {"point": point, "distance": distance, "roll": roll, "notes": list(pose.notes), "t": now}
        if pose.problem:
            self.follow.stats.rejected += 1
            self.follow.stats.last_reject_reason = pose.problem
            return f"Refused: {pose.problem}"
        check = self.follow.on_target(
            pose.position, now, orientation=pose.orientation, orientation_held=pose.clamped, aim=pose.aim
        )
        if self.follow.turn_notice:
            self._event(self.follow.turn_notice)
            self.follow.turn_notice = None
        if check.verdict in (Verdict.REJECT, Verdict.IGNORED):
            return _target_result(check, self.follow.last_angles)
        text = "Looking" if check.verdict is Verdict.FOLLOW else "Approaching slowly, then looking"
        notes = list(pose.notes)
        if check.clamped and "held to the box" not in notes:
            notes.append("held to the box")
        return text + (f", {', '.join(notes)}" if notes else "")

    def _set_look_axis(self, axis: str, length: float | None) -> str:
        new = LookSetting(axis, self.look_setting.length if length is None else length)
        offset = self._object_offset(new)
        if offset != self.gate.object_offset:
            if self.follow.state.moving or self.player.active:
                return "Cannot change the look axis or object length while the arm moves. Stop or wait, then send it again"
            try:
                pose = self.gate.actual_pose()
                here = quat_from_rotvec(tuple(pose[3:]))
                end = tuple(p + o for p, o in zip(pose[:3], rotate(here, offset)))
                if not self.gate.workspace.contains(end, tol=1e-3):
                    return (
                        "Cannot set the object length: from where the tool is, its end would be outside the box. "
                        "Move the tool up or in first"
                    )
            except DriverError:
                pass  # not connected; the gate checks again before any motion
        self.look_setting = new
        self.gate.set_object(offset)
        text = f"Look axis {new.axis}, object {units.cm(new.length):.0f} cm"
        self._event(text)
        return text

    def _look_info(self) -> dict[str, Any]:
        last = self._last_look
        info: dict[str, Any] = {
            "axis": self.look_setting.axis,
            "length": self.look_setting.length,
            "pivot_height": self.config.look.pivot_height,
            "last": None,
        }
        if last is not None:
            info["last"] = {
                "point": [round(v, 4) for v in last["point"]],
                "distance": round(last["distance"], 4),
                "roll": round(last["roll"], 4),
                "notes": last["notes"],
                "age": round(max(0.0, self._clock() - last["t"]), 2),
            }
        return info

    def _target_info(self) -> dict[str, Any] | None:
        """The latest target as sent and as accepted, and the filtered goal, for the window."""
        last = self.follow.last_target
        if last is None:
            return None
        requested, accepted, t = last
        goal = self.follow.goal
        sent_angles, used_angles = self.follow.last_angles
        return {
            "angles_requested": [round(v, 4) for v in sent_angles],
            "angles": [round(v, 4) for v in used_angles],
            "axes": _axes(
                self.follow.orientation_goal
                if self.follow.looking and self.follow.orientation_goal is not None
                else tool_orientation(quat_from_rotvec(self.config.tool.orientation), *used_angles)
            ),
            "requested": [round(v, 4) for v in requested],
            "accepted": [round(v, 4) for v in accepted] if accepted else None,
            "goal": [round(v, 4) for v in goal] if goal else None,
            "age": round(max(0.0, self._clock() - t), 2),
        }

    def _status_text(self) -> str:
        if self.gate.latched:
            return f"Stopped: {self.gate.latch_reason}"
        if self.player.active:
            return self.player.text()
        rec = self.recorder.current
        if rec is not None:
            seconds = max(0, len(rec.q) - 1) / rec.rate_hz
            if rec.full:
                return f'Recording "{rec.name}" is full at {seconds:.0f} s. Save or discard it'
            how = "guide the arm by hand" if rec.freedrive else "from targets"
            return f'Recording "{rec.name}", {how}: {seconds:.1f} s'
        text = self.follow.move_text() if self.mode == "move" else _MODE_TEXT.get(self.mode, self.mode)
        if self.mode == "follow" and self.follow.looking:
            text = "Looking"
        turn = self.follow.turn_left()
        if turn > TURN_NOTICE:
            text += f", turning the tool ({math.degrees(turn):.0f}° to go)"
        return text

    @property
    def mode(self) -> str:
        if self.gate.latched:
            return "stopped"
        if self.player.active:
            return "clip"
        if self._freedrive_recording():
            return "record"
        return self.follow.state.value

    def state_message(self, snap: dict[str, Any] | None = None) -> Message | None:
        snap = snap or self.snapshot()
        if snap["position"] is None:
            return None
        return state_message(snap["position"], snap["mode"], snap["busy"], snap.get("angles"))

    def status_updates(self, snap: dict[str, Any] | None = None) -> list[Message]:
        """Status messages for anything that changed since the last call."""
        events = []
        while self._events:
            events.append(self._events.popleft())
        return [status_message(t) for t in events + self._status.update(snap or self.snapshot())]


class ServoLoop(threading.Thread):
    """Calls Bridge.tick once per servo period."""

    def __init__(self, bridge: Bridge, period: float) -> None:
        super().__init__(name="servo-loop", daemon=True)
        self._bridge = bridge
        self._period = period
        self._stopping = threading.Event()
        self.late_ticks = 0

    def run(self) -> None:
        next_t = time.monotonic()
        while not self._stopping.is_set():
            try:
                self._bridge.tick()
            except Exception as e:  # Stopping wins: never let the loop die moving.
                self._bridge.fault(e)
            next_t += self._period
            delay = next_t - time.monotonic()
            if delay > 0:
                self._stopping.wait(delay)
            elif delay < -self._period:
                self.late_ticks += 1
                next_t = time.monotonic()

    def stop(self) -> None:
        self._stopping.set()
        self.join(timeout=2.0)


@dataclass
class _StatusTracker:
    clock: Callable[[], float]
    mode: str = ""
    stop_count: int = 0
    rejected: int = 0
    clamped: int = 0
    last_sent: dict[str, float] = field(default_factory=dict)

    def update(self, snap: dict[str, Any]) -> list[str]:
        out: list[str] = []
        if snap["stop_count"] != self.stop_count:
            self.stop_count = snap["stop_count"]
            if not snap["latched"]:
                out.append(f"Paused: {snap['last_stop_reason']}")
        if snap["mode"] != self.mode:
            self.mode = snap["mode"]
            # Clips, recording and moves have their own events, and a pause was just reported above.
            if self.mode not in ("clip", "record", "paused", "move"):
                out.append(_MODE_TEXT.get(self.mode, self.mode) if self.mode != "stopped" else f"Stopped: {snap['latch_reason']}")
        t = snap["targets"]
        if t["rejected"] != self.rejected:
            self.rejected = t["rejected"]
            out += self._throttled(f"Rejected: {t['last_reject_reason']}", "rejected")
        if t["clamped"] != self.clamped:
            self.clamped = t["clamped"]
            out += self._throttled("Target clamped to the workspace box", "clamped")
        return out

    def _throttled(self, text: str, key: str) -> list[str]:
        now = self.clock()
        if now - self.last_sent.get(key, -1e9) < REPEAT_STATUS_AFTER_S:
            return []
        self.last_sent[key] = now
        return [text]


# Ranges the window's sliders offer. Wider values are still allowed in the config.
FILTER_RANGES = {"min_cutoff": (0.05, 10.0), "beta": (0.0, 10.0)}

# Messages sent many times a second, kept as one row in the window's list.
STREAMED = ("/target", "/look")
STALL_DROPPED = "Dropped: it came in just after the bridge stalled"

# The smallest working area, on each side.
MIN_AREA_SIDE = 0.05  # m

_MODE_TEXT = {
    "idle": "Idle, waiting for targets",
    "paused": "Paused. Targets stopped, and the arm moves again when they come back",
    "approach": "Moving slowly to the first target",
    "follow": "Following",
}


def _cm_point(p) -> str:
    return "[" + ", ".join(f"{units.cm(v):.1f}" for v in p) + "]"


def _target_result(check: TargetCheck, angles: tuple) -> str:
    """What happened to one /target, in words for the window's message list."""
    if check.verdict is Verdict.REJECT:
        return f"Refused: {check.reason}"
    if check.verdict is Verdict.IGNORED:
        return f"Ignored: {check.reason}"
    sent, used = angles
    held = [f"{units.cm(v):.1f}" for v in check.point or ()]
    text = "Following" if check.verdict is Verdict.FOLLOW else "Approaching slowly"
    if check.clamped:
        text += f", held to the box at [{', '.join(held)}] cm"
    if any(abs(a - b) > 1e-6 for a, b in zip(sent, used)):
        text += ", angles held to " + ", ".join(f"{units.deg(a):.0f}°" for a in used)
    return text


def _axes(q: Quat) -> dict[str, list[float]]:
    """The tool's x, y and z axes in the base frame, for drawing. z points out of the fingers."""
    m = matrix(q)
    return {axis: [round(m[i][j], 4) for i in range(3)] for j, axis in enumerate("xyz")}
