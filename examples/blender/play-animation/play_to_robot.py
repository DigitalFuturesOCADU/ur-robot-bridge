"""Play an animation on the robot: a Blender sender for UR Robot Bridge.

Run this from Blender's Text Editor (Run Script). It adds a "UR Bridge" tab to
the 3D View's sidebar (press N) with Start, Stop and Resume.

Start samples the position of the object named "Target" over the scene's frame
range, measured from an empty named "RobotBase" if there is one. It checks the
path against the bridge's box and the 5 cm step limit, then moves the arm to the
first point with /move, waits for "Arrived", and streams the rest as /target,
30 a second, while the animation plays in the viewport.

Blender is Z up and right-handed, in metres, the same axes as the robot's base
frame. So a point in Blender is the robot point in cm divided by 100.

Messages go over OSC to the bridge on 127.0.0.1 port 9000. The bridge's replies
come back on port 9001, which only one program can listen on at a time.
Blender's Python has no python-osc, so a small OSC encoder is written out below.
"""

import math
import socket
import struct
import time

import bpy

BRIDGE = ("127.0.0.1", 9000)     # the bridge listens for OSC here
REPLY_PORT = 9001                # and sends /state, /status and /workspace back here
RATE = 30                        # targets a second
MAX_STEP_CM = 5.0                # the bridge refuses bigger jumps between two targets
SPEED_CAP_CM_S = 25.0            # the bridge's usual speed cap. Faster parts lag behind
FALLBACK_BOX = ((-40.0, -90.0, 15.0), (40.0, -40.0, 65.0))   # cm, used only if the bridge does not answer
TARGET_NAME = "Target"
BASE_NAME = "RobotBase"


# ---------------------------------------------------------------------------
# OSC, written by hand. Each message is the address, a type tag string, then
# the arguments, all padded to 4 bytes.

def _osc_string(text):
    data = text.encode("utf-8")
    return data + b"\0" * (4 - len(data) % 4)   # at least one zero byte


def osc_message(address, *args):
    """Encode one OSC message. Numbers are sent as 32-bit floats."""
    tags = ","
    data = b""
    for arg in args:
        if isinstance(arg, str):
            tags += "s"
            data += _osc_string(arg)
        else:
            tags += "f"
            data += struct.pack(">f", float(arg))
    return _osc_string(address) + _osc_string(tags) + data


def _read_string(packet, i):
    end = packet.index(b"\0", i)
    text = packet[i:end].decode("utf-8")
    return text, (end + 4) & ~3   # skip the padding


def osc_parse(packet):
    """Decode one OSC message into (address, [args]), or None if it is not one."""
    try:
        address, i = _read_string(packet, 0)
        if not address.startswith("/"):
            return None   # a bundle or something else
        tags, i = _read_string(packet, i)
        args = []
        for tag in tags[1:]:
            if tag == "f":
                args.append(struct.unpack_from(">f", packet, i)[0])
                i += 4
            elif tag == "i":
                args.append(struct.unpack_from(">i", packet, i)[0])
                i += 4
            elif tag == "d":
                args.append(struct.unpack_from(">d", packet, i)[0])
                i += 8
            elif tag == "h":
                args.append(struct.unpack_from(">q", packet, i)[0])
                i += 8
            elif tag == "s":
                text, i = _read_string(packet, i)
                args.append(text)
            elif tag in "TFN":
                args.append({"T": True, "F": False, "N": None}[tag])
            else:
                return None
        return address, args
    except (ValueError, struct.error, UnicodeDecodeError):
        return None


class Link:
    """Sends OSC to the bridge and keeps what it sends back."""

    def __init__(self):
        self.out = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        self.inp = None
        self.error = ""
        inp = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        try:
            inp.bind(("127.0.0.1", REPLY_PORT))
        except OSError:
            inp.close()
            self.error = (f"Port {REPLY_PORT} is in use by another program, so the bridge's replies "
                          "cannot be read here. Close it and run this script again.")
        else:
            inp.setblocking(False)
            self.inp = inp
        self.state = None        # latest /state as a dict
        self.status = ""         # latest /status text
        self.new_statuses = []   # /status texts since the last time they were taken
        self.box = None          # latest /workspace as (min, max) in cm
        self.last_heard = 0.0

    def send(self, address, *args):
        try:
            self.out.sendto(osc_message(address, *args), BRIDGE)
        except OSError as e:
            self.status = f"Could not send {address}: {e}"

    def poll(self):
        """Read everything waiting on the reply port. Never blocks."""
        while self.inp is not None:
            try:
                packet, _ = self.inp.recvfrom(65536)
            except OSError:
                return   # nothing more waiting
            msg = osc_parse(packet)
            if msg is None:
                continue
            self.last_heard = time.monotonic()
            address, args = msg
            if address == "/state" and len(args) >= 5:
                x, y, z, mode, busy = args[:5]
                self.state = {"x": x, "y": y, "z": z, "mode": mode, "busy": bool(busy)}
            elif address == "/status" and args:
                self.status = str(args[0])
                self.new_statuses.append(self.status)
            elif address == "/workspace" and len(args) >= 6:
                self.box = (tuple(args[0:3]), tuple(args[3:6]))

    def take_statuses(self):
        texts, self.new_statuses = self.new_statuses, []
        return texts

    def hearing(self):
        return time.monotonic() - self.last_heard < 1.0

    def close(self):
        self.out.close()
        if self.inp is not None:
            self.inp.close()


# ---------------------------------------------------------------------------
# The path: where the Target is, 30 times a second, over the animation.

def frame_range(scene):
    if scene.use_preview_range:
        return scene.frame_preview_start, scene.frame_preview_end
    return scene.frame_start, scene.frame_end


def frames_per_second(scene):
    return scene.render.fps / scene.render.fps_base


def to_robot_cm(target, base, depsgraph):
    """The target's position in cm in the robot's base frame."""
    position = target.evaluated_get(depsgraph).matrix_world.translation
    if base is not None:
        # Measure from RobotBase, ignoring its scale.
        location, rotation, _ = base.evaluated_get(depsgraph).matrix_world.decompose()
        position = rotation.inverted() @ (position - location)
    return tuple(round(v * 100.0, 3) for v in position)


def sample_path(context, target, base):
    """Sample the target RATE times a second over the frame range. Returns (path, frames)."""
    scene = context.scene
    first, last = frame_range(scene)
    fps = frames_per_second(scene)
    seconds = (last - first) / fps
    times = [i / RATE for i in range(int(seconds * RATE) + 1)]
    if times[-1] < seconds:
        times.append(seconds)
    frames = [first + t * fps for t in times]

    was = scene.frame_current
    path = []
    for f in frames:
        scene.frame_set(math.floor(f), subframe=f - math.floor(f))
        path.append(to_robot_cm(target, base, context.evaluated_depsgraph_get()))
    scene.frame_set(was)
    return path, frames


def check_path(path, box_min, box_max, rate=RATE):
    """Problems that stop the path from playing, and warnings that do not."""
    problems, warnings = [], []
    for i, p in enumerate(path):
        outside = [axis for axis, v, lo, hi in zip("xyz", p, box_min, box_max) if not lo <= v <= hi]
        if outside:
            problems.append(f"At {i / rate:.2f} s the target is at {_cm(p)} cm, outside the box on {', '.join(outside)}. "
                            f"The box is {_box(box_min, box_max)}.")
            break
    fastest = 0.0
    for i in range(1, len(path)):
        step = sum((a - b) ** 2 for a, b in zip(path[i], path[i - 1])) ** 0.5
        if step > MAX_STEP_CM:
            problems.append(f"At {i / rate:.2f} s the target jumps {step:.1f} cm in one step, over the "
                            f"{MAX_STEP_CM:.0f} cm limit. Slow the animation down there.")
            break
        fastest = max(fastest, step * rate)
    if not problems and fastest > SPEED_CAP_CM_S:
        warnings.append(f"Parts of the path go {fastest:.0f} cm/s, over the bridge's {SPEED_CAP_CM_S:.0f} cm/s cap. "
                        "The arm will lag behind there.")
    return problems, warnings


def _cm(p):
    return "(" + ", ".join(f"{v:.1f}" for v in p) + ")"


def _box(lo, hi):
    return ", ".join(f"{a} {lo[i]:.0f} to {hi[i]:.0f}" for i, a in enumerate("xyz")) + " cm"


# ---------------------------------------------------------------------------
# The player. One timer runs it, on Blender's main thread: it reads replies,
# and moves through the steps below. Each tick must be quick, or Blender stutters.
#
#   idle -> asking for the box -> moving to the first point -> streaming -> idle

class Player:
    def __init__(self):
        self.link = Link()
        self.phase = "idle"
        self.message = self.link.error or "Press Start to play the animation on the robot."
        self.warning = ""
        self.path, self.frames = [], []
        self.scene_name = ""
        self.started = 0.0
        self.index = 0
        self._shown = None

    # Buttons

    def start(self, context):
        if self.phase != "idle":
            return "Already running. Press Stop first."
        if self.link.inp is None:
            return self.link.error
        target = bpy.data.objects.get(TARGET_NAME)
        if target is None:
            return f'There is no object named "{TARGET_NAME}".'
        base = bpy.data.objects.get(BASE_NAME)
        self.path, self.frames = sample_path(context, target, base)
        if len(self.path) < 2:
            return "The frame range is too short to play."
        self.scene_name = context.scene.name
        self.warning = "" if base else f'No "{BASE_NAME}" empty, so positions are measured from the world origin.'
        self.link.box = None
        self.link.send("/workspace")
        self.started = time.monotonic()
        self.phase = "box"
        self.message = "Asking the bridge for the box..."
        return None

    def stop(self):
        self.link.send("/stop")
        self.phase = "idle"
        self.message = "Stopped. Resume clears the stop."

    def resume(self):
        self.link.send("/resume")
        self.message = "Sent /resume."

    # The timer

    def tick(self):
        self.link.poll()
        statuses = self.link.take_statuses()
        stopped = (self.link.state or {}).get("mode") == "stopped" or any(
            s.startswith(("Stopped", "Cannot", "Error")) for s in statuses)
        wait = 1.0 / RATE

        if self.phase == "box":
            if self.link.box is not None or time.monotonic() - self.started > 1.0:
                self._check_and_move()

        elif self.phase == "to_start":
            if stopped:
                self._finish(f"Did not start: {self.link.status}")
            elif any(s.startswith("Arrived") for s in statuses):
                self.phase = "stream"
                self.index = 0
                self.started = time.monotonic()
                self.message = "Playing."
            elif time.monotonic() - self.started > 120:
                self._finish("Gave up waiting for the arm to arrive at the first point.")

        elif self.phase == "stream":
            if stopped:
                self._finish(f"Stopped while playing: {self.link.status}")
            else:
                wait = self._send_next()

        elif self.phase == "settle":
            # The arm trails the stream a little. Keep sending the last point until
            # the tool gets there, or the bridge would pause it short of the end.
            if stopped:
                self._finish(f"Stopped while playing: {self.link.status}")
            elif self._near_end() or time.monotonic() - self.started > 10:
                self._finish("Finished. The arm holds at the last point.")
            else:
                self.link.send("/target", *self.path[-1])

        self._redraw_if_changed()
        return wait

    def _check_and_move(self):
        if self.link.box is not None:
            box_min, box_max = self.link.box
        else:
            box_min, box_max = FALLBACK_BOX
            heard = "" if self.link.hearing() else " Nothing heard from it at all. Is UR Robot Bridge open?"
            self.warning = f"The bridge did not send its box, so the usual lab box is used.{heard}"
        problems, warnings = check_path(self.path, box_min, box_max)
        if problems:
            self._finish("Not played. " + problems[0])
            return
        if warnings:
            self.warning = warnings[0]
        # A far first target would start a slow approach, so go there first and wait.
        self.link.send("/move", *self.path[0])
        self.phase = "to_start"
        self.started = time.monotonic()
        self.message = f"Moving to the first point {_cm(self.path[0])} cm. Waiting for Arrived..."

    def _send_next(self):
        point = self.path[self.index]
        self.link.send("/target", *point)
        scene = bpy.data.scenes.get(self.scene_name)
        if scene is not None:   # show the same moment in the viewport
            f = self.frames[self.index]
            scene.frame_set(math.floor(f), subframe=f - math.floor(f))
        self.index += 1
        if self.index >= len(self.path):
            self.phase = "settle"
            self.started = time.monotonic()
            self.message = "Played. Waiting for the arm to reach the last point..."
            return 1.0 / RATE
        # Keep to the clock, so 30 targets go out each second.
        return max(0.001, self.started + self.index / RATE - time.monotonic())

    def _near_end(self, within_cm=0.5):
        state = self.link.state
        if not state:
            return False
        end = self.path[-1]
        return math.dist((state["x"], state["y"], state["z"]), end[:3]) <= within_cm

    def _finish(self, message):
        self.phase = "idle"
        self.message = message

    def _redraw_if_changed(self):
        state = self.link.state or {}
        shown = (self.message, self.warning, self.link.status, state.get("mode"), self.link.hearing(),
                 round(state.get("x", 0)), round(state.get("y", 0)), round(state.get("z", 0)))
        if shown == self._shown:
            return
        self._shown = shown
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()

    def close(self):
        self.link.close()


def player():
    return bpy.app.driver_namespace.get(_KEY)


# ---------------------------------------------------------------------------
# The sidebar panel and its buttons.

class URBRIDGE_OT_play_start(bpy.types.Operator):
    bl_idname = "ur_bridge_play.start"
    bl_label = "Start"
    bl_description = "Check the animation, move the arm to its first point, then play it on the robot"

    def execute(self, context):
        problem = player().start(context)
        if problem:
            player().message = problem
            self.report({"WARNING"}, problem)
            return {"CANCELLED"}
        return {"FINISHED"}


class URBRIDGE_OT_play_stop(bpy.types.Operator):
    bl_idname = "ur_bridge_play.stop"
    bl_label = "Stop"
    bl_description = "Send /stop to the bridge"

    def execute(self, context):
        player().stop()
        return {"FINISHED"}


class URBRIDGE_OT_play_resume(bpy.types.Operator):
    bl_idname = "ur_bridge_play.resume"
    bl_label = "Resume"
    bl_description = "Send /resume, which clears a stop this script made"

    def execute(self, context):
        player().resume()
        return {"FINISHED"}


class URBRIDGE_PT_play(bpy.types.Panel):
    bl_label = "Play to robot"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "UR Bridge"

    def draw(self, context):
        p = player()
        col = self.layout.column()
        col.label(text="Hearing the bridge" if p.link.hearing() else "Not hearing the bridge. Is it open?")
        if p.link.state:
            s = p.link.state
            col.label(text=f"Mode: {s['mode']}{' (busy)' if s['busy'] else ''}")
            col.label(text=f"Tool at {s['x']:.1f}, {s['y']:.1f}, {s['z']:.1f} cm")
        row = col.row()
        row.operator(URBRIDGE_OT_play_start.bl_idname, icon="PLAY")
        row.operator(URBRIDGE_OT_play_stop.bl_idname, icon="CANCEL")
        col.operator(URBRIDGE_OT_play_resume.bl_idname)
        for text in (p.message, p.warning, p.link.status):
            if text:
                _wrapped(col, text)


def _wrapped(layout, text, width=40):
    """The sidebar does not wrap text, so split it into lines."""
    line = ""
    for word in text.split():
        if line and len(line) + len(word) > width:
            layout.label(text=line)
            line = ""
        line = f"{line} {word}".strip()
    if line:
        layout.label(text=line)


# ---------------------------------------------------------------------------
# Running the script again replaces the old player, its timer and its socket.

_KEY = "ur_bridge_play"
CLASSES = (URBRIDGE_OT_play_start, URBRIDGE_OT_play_stop, URBRIDGE_OT_play_resume, URBRIDGE_PT_play)


def _tick():
    p = player()
    if p is None:
        return None
    try:
        return p.tick()
    except Exception as e:   # keep the timer alive, and stop sending
        p.phase = "idle"
        p.message = f"Something went wrong, so sending stopped: {e}"
        print(f"UR Bridge: {e!r}")
        return 1.0 / RATE


def register():
    old = bpy.app.driver_namespace.pop(_KEY, None)
    if old is not None:
        old.shutdown()   # the last run's timer, buttons and socket

    p = Player()

    def shutdown():
        if bpy.app.timers.is_registered(_tick):
            bpy.app.timers.unregister(_tick)
        for cls in reversed(CLASSES):
            try:
                bpy.utils.unregister_class(cls)
            except RuntimeError:
                pass
        p.close()

    p.shutdown = shutdown   # kept with the player, for the next run of the script
    bpy.app.driver_namespace[_KEY] = p
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.timers.register(_tick, first_interval=0.1)


if __name__ == "__main__":
    register()
