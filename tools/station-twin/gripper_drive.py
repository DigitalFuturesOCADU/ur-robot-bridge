"""Move the real gripper from Blender, live, beside Animaquina's link to the arm.

It adds "Control the gripper" to the Gripper tab. While it is on, the gripper on
the robot follows "amount" on the station twin, so the slider moves it, and so
do keyframes while they play. It uses the robot address set in Animaquina.

The gripper has its own connection on the robot, the Robotiq Grippers URCap on
port 63352, so this does not touch the arm or Animaquina's connection to it. It
also does not go through UR Robot Bridge. Speed and force stop at the same caps
as in an exported program.

It never activates the gripper, because activating moves the fingers. It turns
itself off when a connection is lost, the gripper stops being ready, or the
robot reports a stop, and stops the fingers if it still can. A grip is kept.
"""

import math
import socket
import threading
import time

from .gripper_export import FORCE_N, FULL_FORCE_N, FULL_SPEED_CM_S, SPEED_CM_S, _held, _register

URCAP_PORT = 63352
DASHBOARD_PORT = 29999   # only asked for the robot's safety status
TIMEOUT_S = 1.0
POLL_S = 0.04
SAFETY_POLL_S = 0.2
STOPPED = "The robot reports a stop"


class LinkError(Exception):
    """Why control ended, in words for people."""


def command(amount, speed, force):
    """The line that sends the fingers to amount (0 open, 1 closed), in cm/s and N, held to the caps."""
    if not all(math.isfinite(v) for v in (amount, speed, force)):
        raise ValueError("The gripper amount, speed and force must be numbers")
    pos = round(max(0.0, min(1.0, amount)) * 255)
    spe = _register(_held(speed, SPEED_CM_S), SPEED_CM_S[0], FULL_SPEED_CM_S)
    grip = _register(_held(force, FORCE_N), FORCE_N[0], FULL_FORCE_N)
    return f"SET POS {pos} SPE {spe} FOR {grip} GTO 1"


class Link:
    """One connection to the gripper, on its own thread. It ends at the first problem and never reconnects."""

    def __init__(self, host, port=URCAP_PORT, dashboard_port=DASHBOARD_PORT):
        self.address, self.dashboard = (host, port), (host, dashboard_port)
        self.ready = False      # the gripper is activated and the robot is not stopped
        self.reported = 0.0     # the opening as the gripper measures it, 0 to 1
        self.moving = False
        self.holding = False    # stopped on an object
        self.ended = None       # why it ended, or None while it runs
        self._wanted = None     # the latest command, only that one waits
        self._lock = threading.Lock()
        self._quit = threading.Event()
        self._thread = threading.Thread(target=self._run, name="gripper-control", daemon=True)
        self._thread.start()

    def move(self, line):
        with self._lock:
            self._wanted = line

    def close(self):
        """Stop the fingers if they are moving, then disconnect."""
        self._quit.set()
        self._thread.join(timeout=3 * TIMEOUT_S)

    # The thread

    def _run(self):
        why = "Off"
        try:
            with socket.create_connection(self.address, TIMEOUT_S) as self._sock, \
                    socket.create_connection(self.dashboard, TIMEOUT_S) as dash:
                self._sock.settimeout(TIMEOUT_S)
                dash.settimeout(TIMEOUT_S)
                self._line(dash)   # its greeting
                try:
                    self._follow(dash)
                except (LinkError, OSError) as e:
                    why = self._words(e)
                self._hold()
        except (LinkError, OSError) as e:
            why = self._words(e) if why == "Off" else why
        self.ready = self.moving = False
        self.ended = why

    @staticmethod
    def _words(e):
        return str(e) if isinstance(e, LinkError) else f"No connection to the gripper ({e})"

    def _follow(self, dash):
        next_safety = 0.0
        while not self._quit.is_set():
            now = time.monotonic()
            if now >= next_safety:
                dash.sendall(b"safetystatus\n")
                status = self._line(dash).split(":")[-1].strip()
                if status not in ("NORMAL", "REDUCED"):
                    raise LinkError(f"{STOPPED}: {status.replace('_', ' ').lower()}")
                next_safety = now + SAFETY_POLL_S
            self._poll()
            self.ready = True
            with self._lock:
                line, self._wanted = self._wanted, None
            if line is not None:
                self._set(line)
                self.moving = True
            self._quit.wait(POLL_S)

    def _poll(self):
        if self._get("STA") != 3:
            raise LinkError("The gripper is not activated. Activate it on the pendant")
        go, obj, self.reported = self._get("GTO"), self._get("OBJ"), self._get("POS") / 255
        # OBJ is also 0 before the first move after activation. GTO is 0 then.
        self.moving, self.holding = go == 1 and obj == 0, obj in (1, 2)

    def _hold(self):
        """Stop a move in progress where it is. Fingers at rest or on an object already stay put."""
        if self.ready and self._get("STA") == 3 and self._get("GTO") == 1 and self._get("OBJ") == 0:
            self._set(f"SET POS {self._get('POS')} GTO 1")

    def _get(self, name):
        self._sock.sendall(f"GET {name}\n".encode())
        reply = self._line(self._sock).split()
        if len(reply) != 2 or reply[0] != name or not reply[1].isdigit():
            raise LinkError("The robot has no gripper that answers")   # it says "?"
        return int(reply[1])

    def _set(self, line):
        self._sock.sendall(line.encode() + b"\n")
        reply = b""
        while len(reply) < 3:   # "ack", which comes without a line ending
            reply += self._some(self._sock, 3 - len(reply))
        if reply != b"ack":
            raise LinkError("The gripper did not take a command")

    def _line(self, sock):
        data = b""
        while not data.endswith(b"\n"):
            data += self._some(sock, 1)
        return data.decode("ascii", "replace").strip()

    @staticmethod
    def _some(sock, n):
        data = sock.recv(n)
        if not data:
            raise OSError("it was closed")
        return data


class Control:
    """Follows a value and passes its changes on to the gripper."""

    def __init__(self, connect=Link):
        self._connect = connect
        self.link = None
        self.host = ""
        self.message = ""
        self._last = None   # the value last seen. None until the gripper's own opening is shown.

    def start(self, host):
        self.stop()
        self.host, self.message, self._last = host, "", None
        self.link = self._connect(host)

    def stop(self, why=""):
        link, self.link = self.link, None
        if link is not None:
            link.close()
        self.message = why

    def tick(self, host, amount, speed, force):
        """Call often. Returns an amount to show in place of the one given, or None."""
        link = self.link
        if link is None:
            return None
        if link.ended is not None:
            self.stop(link.ended)
        elif host != self.host:
            self.stop("The robot address in Animaquina changed")
        elif not link.ready:
            return None
        elif self._last is None:
            # Start from where the fingers are, so turning this on moves nothing.
            self._last = link.reported
            return link.reported
        elif abs(amount - self._last) > 1e-4:
            self._last = amount
            link.move(command(amount, speed, force))
        return None

    def status(self):
        link = self.link
        if link is None:
            return self.message or "Off. The slider moves only the picture"
        if not link.ready:
            return "Connecting"
        doing = "moving" if link.moving else "holding an object" if link.holding else "still"
        return f"On: {doing}, at {link.reported:.2f}"


# ---------------------------------------------------------------------------
# Blender

try:
    import bpy
except ImportError:   # the tests use the part above without Blender
    bpy = None

if bpy is not None:
    from . import gripper_live
    from .gripper_export import active_slot

    RATE = 30
    control = Control()
    _shown = None

    def robot_address(context):
        """The address of the UR robot chosen in Animaquina, or an empty string."""
        slot = active_slot(context)
        return slot.endpoint.strip() if slot is not None and slot.robot_type == "UR" else ""

    def _tick():
        global _shown
        try:
            body = bpy.data.objects.get(gripper_live.GRIPPER)
            scene = bpy.context.scene
            if control.link is not None and body is None:
                control.stop("This file has no gripper")
            elif control.link is not None and gripper_live.live().listener is not None:
                control.stop("Off, because Show live sets Amount now")
            elif control.link is not None:
                show = control.tick(robot_address(bpy.context), body["amount"],
                                    scene.station_gripper_speed, scene.station_gripper_force)
                if show is not None:
                    body["amount"] = show
                    body.update_tag()
        except Exception as e:   # keep the timer, stop the fingers, and say what went wrong
            control.stop(f"Turned off: {e}")
            print(f"Gripper control: {e!r}")
        now = control.status()
        if now != _shown:
            _shown = now
            gripper_live.redraw()
        return 1.0 / RATE

    @bpy.app.handlers.persistent
    def _file_closing(_file):
        control.stop()

    class STATION_OT_gripper_control(bpy.types.Operator):
        bl_idname = "station.gripper_control"
        bl_label = "Control the gripper"
        bl_description = "Make the gripper on the robot follow Amount, from the slider or from keyframes"

        @classmethod
        def poll(cls, context):
            if control.link is None and not robot_address(context):
                cls.poll_message_set("Set the robot's address in Animaquina first")
                return False
            return True

        def invoke(self, context, event):
            if control.link is not None:
                return self.execute(context)
            return context.window_manager.invoke_confirm(
                self, event, title="Control the gripper?", confirm_text="Control the gripper",
                message=f"The gripper on {robot_address(context)} will follow Amount. Keep hands clear of the fingers.")

        def execute(self, context):
            if control.link is not None:
                control.stop()
            else:
                shown = gripper_live.live()
                if shown is not None:
                    shown.stop()   # the bridge's display would set Amount too
                control.start(robot_address(context))
            gripper_live.redraw()
            return {"FINISHED"}

    class STATION_PT_gripper_control(bpy.types.Panel):
        bl_label = "Control the gripper"
        bl_space_type = "VIEW_3D"
        bl_region_type = "UI"
        bl_category = "Gripper"
        bl_order = 1

        def draw(self, context):
            layout, scene = self.layout, context.scene
            host = robot_address(context)
            on = control.link is not None
            layout.label(text=f"Robot: {host}" if host else "No robot address set in Animaquina")
            row = layout.row()
            row.alert = on
            row.operator(STATION_OT_gripper_control.bl_idname, depress=on, icon="PAUSE" if on else "PLAY",
                         text="Stop control" if on else "Control the gripper")
            layout.label(text=control.status())
            col = layout.column(align=True)
            col.prop(scene, "station_gripper_speed", text="Speed (cm/s)")
            col.prop(scene, "station_gripper_force", text="Force (N)")

    CLASSES = (STATION_OT_gripper_control, STATION_PT_gripper_control)

    def register():
        for cls in CLASSES:
            bpy.utils.register_class(cls)
        bpy.app.handlers.load_pre.append(_file_closing)
        bpy.app.timers.register(_tick, first_interval=0.1, persistent=True)

    def unregister():
        control.stop()
        bpy.app.timers.unregister(_tick)
        bpy.app.handlers.load_pre.remove(_file_closing)
        for cls in reversed(CLASSES):
            bpy.utils.unregister_class(cls)
