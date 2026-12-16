"""UR Robot Bridge starter for Blender.

Change next_target() to make your own motion. Everything else sends it to the
bridge, shows what the robot is doing, and gives you a Stop.

Run this from Blender's Text Editor (Run Script). It adds a "UR Bridge" tab to
the 3D View's sidebar (press N). Nothing is sent until you tick Drive.

Positions are in centimetres in the robot's base frame: x sideways, y negative
toward the table, z up. Blender is Z up and right-handed, in metres, the same
axes. So a Blender position times 100 is the robot point in cm.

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
RATE = 30                        # at most 30 targets a second
FALLBACK_BOX = ((-40.0, -90.0, 15.0), (40.0, -40.0, 65.0))   # cm, until the bridge sends the real box


# ---------------------------------------------------------------------------
# Your motion goes here. t is the seconds since Drive was ticked. Return a
# point (x, y, z) in cm, or None to send nothing, and the arm pauses a quarter
# of a second later. Keep each step small: the bridge refuses a jump of more
# than 5 cm between two targets.
#
# This one goes round a circle 20 cm across in the middle of the box, at
# about 5 cm/s. To follow an object named "Target" instead, move it slowly and use
#     obj = bpy.data.objects.get("Target")
#     return None if obj is None else tuple(v * 100 for v in obj.matrix_world.translation)

def next_target(t):
    box_min, box_max = starter().box()
    cx, cy, cz = ((lo + hi) / 2 for lo, hi in zip(box_min, box_max))
    angle = t * 0.5   # radians
    return (cx + 10 * math.cos(angle), cy + 10 * math.sin(angle), cz)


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
            elif address == "/workspace" and len(args) >= 6:
                self.box = (tuple(args[0:3]), tuple(args[3:6]))

    def hearing(self):
        return time.monotonic() - self.last_heard < 1.0

    def close(self):
        self.out.close()
        if self.inp is not None:
            self.inp.close()




# ---------------------------------------------------------------------------
# The starter. One timer runs it on Blender's main thread, 30 times a second:
# it reads the bridge's replies, and sends next_target() while Drive is on.
# Each tick must be quick, or Blender stutters.

class Starter:
    def __init__(self):
        self.link = Link()
        self.drive_started = None   # when Drive was ticked, or None
        self.ticks = 0
        self.next_send = 0.0
        self.last_target = None
        self.problem = ""
        self._shown = None

    def box(self):
        return self.link.box or FALLBACK_BOX

    def drive_changed(self, on):
        self.drive_started = time.monotonic() if on else None
        self.next_send = 0.0
        self.last_target = None
        if on:
            self.link.send("/workspace")

    def stop(self):
        bpy.context.window_manager.ur_bridge_drive = False
        self.link.send("/stop")

    def tick(self):
        self.link.poll()
        self.ticks += 1
        if self.link.box is None and self.ticks % (2 * RATE) == 1:
            self.link.send("/workspace")   # ask again every 2 s until the box comes

        now = time.monotonic()
        if self.drive_started is not None and now >= self.next_send:
            # Keep to the clock, so a slow frame does not bunch targets up.
            self.next_send = max(self.next_send + 1.0 / RATE, now)
            point = next_target(now - self.drive_started)
            self.last_target = point
            if point is not None:
                self.link.send("/target", *point)

        self._redraw_if_changed()
        if self.drive_started is None:
            return 1.0 / RATE
        return max(0.001, self.next_send - time.monotonic())   # seconds until the next tick

    def _redraw_if_changed(self):
        state = self.link.state or {}
        shown = (self.link.status, state.get("mode"), state.get("busy"), self.link.hearing(), self.problem,
                 round(state.get("x", 0)), round(state.get("y", 0)), round(state.get("z", 0)), self.link.box)
        if shown == self._shown:
            return
        self._shown = shown
        for window in bpy.context.window_manager.windows:
            for area in window.screen.areas:
                if area.type == "VIEW_3D":
                    area.tag_redraw()

    def close(self):
        self.link.close()


def starter():
    return bpy.app.driver_namespace.get(_KEY)


# ---------------------------------------------------------------------------
# The sidebar panel, the Drive checkbox and the Stop button.

def _drive_changed(wm, context):
    s = starter()
    if s is not None:
        s.drive_changed(wm.ur_bridge_drive)


class URBRIDGE_OT_starter_stop(bpy.types.Operator):
    bl_idname = "ur_bridge_starter.stop"
    bl_label = "Stop"
    bl_description = "Turn Drive off and send /stop to the bridge"

    def execute(self, context):
        starter().stop()
        return {"FINISHED"}


class URBRIDGE_PT_starter(bpy.types.Panel):
    bl_label = "UR Robot Bridge"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "UR Bridge"

    def draw(self, context):
        s = starter()
        col = self.layout.column()
        if s.link.error:
            _wrapped(col, s.link.error)
        col.label(text="Hearing the bridge" if s.link.hearing() else "Not hearing the bridge. Is it open?")
        if s.link.state:
            st = s.link.state
            col.label(text=f"Mode: {st['mode']}{' (busy)' if st['busy'] else ''}")
            col.label(text=f"Tool at {st['x']:.1f}, {st['y']:.1f}, {st['z']:.1f} cm")
        lo, hi = s.box()
        col.label(text=f"Box x {lo[0]:.0f}..{hi[0]:.0f}  y {lo[1]:.0f}..{hi[1]:.0f}  z {lo[2]:.0f}..{hi[2]:.0f} cm"
                       + ("" if s.link.box else " (not from the bridge yet)"))
        row = col.row()
        row.prop(context.window_manager, "ur_bridge_drive", text="Drive")
        row.operator(URBRIDGE_OT_starter_stop.bl_idname, icon="CANCEL")
        for text in (s.problem, s.link.status):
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
# Running the script again replaces the old starter, its timer and its socket.

_KEY = "ur_bridge_starter"
CLASSES = (URBRIDGE_OT_starter_stop, URBRIDGE_PT_starter)


def _tick():
    s = starter()
    if s is None:
        return None
    try:
        return s.tick()
    except Exception as e:   # keep the timer alive, and stop sending
        s.problem = f"Something went wrong, so Drive is off: {e}"
        print(f"UR Bridge: {e!r}")
        bpy.context.window_manager.ur_bridge_drive = False
        return 1.0 / RATE


def register():
    old = bpy.app.driver_namespace.pop(_KEY, None)
    if old is not None:
        old.shutdown()   # the last run's timer, buttons and socket

    s = Starter()

    def shutdown():
        if bpy.app.timers.is_registered(_tick):
            bpy.app.timers.unregister(_tick)
        for cls in reversed(CLASSES):
            try:
                bpy.utils.unregister_class(cls)
            except RuntimeError:
                pass
        s.close()

    s.shutdown = shutdown   # kept with the starter, for the next run of the script
    bpy.app.driver_namespace[_KEY] = s
    bpy.types.WindowManager.ur_bridge_drive = bpy.props.BoolProperty(
        name="Drive", description="Send targets to the bridge", default=False, update=_drive_changed)
    bpy.context.window_manager.ur_bridge_drive = False   # always start with Drive off
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    s.link.send("/workspace")
    bpy.app.timers.register(_tick, first_interval=0.1)


if __name__ == "__main__":
    register()
