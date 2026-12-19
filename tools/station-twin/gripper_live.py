"""Show the real gripper's opening on the station twin, live.

Press the Run Script button (the triangle above this text). It adds a "Gripper"
tab to the 3D View's sidebar (press N there). Click Show live, and while the
bridge runs on this computer the fingers follow the real gripper.

This only reads. It listens to the bridge and never sends it a message, so it
cannot move the gripper or the arm. The arm in this file does not follow.

It uses the bridge's WebSocket, which any number of programs can listen to at
once, so it works beside your own sketch or script. It needs no add-on.
"""

import base64
import json
import os
import socket
import struct
import threading
import time

import bpy

BRIDGE = ("127.0.0.1", 8765)   # the bridge's WebSocket, on this computer
GRIPPER = "Gripper_Robotiq_2F-140"   # the object with the "amount" property
RATE = 30                      # times a second the fingers are updated

# What the bridge reports as "amount" with the real gripper fully open and fully
# closed. Robotiq says 0 and 1. If a lab gripper reads, say, 0.02 and 0.9 at its
# ends, put those here and the fingers will match it.
READS_OPEN = 0.0
READS_CLOSED = 1.0


# ---------------------------------------------------------------------------
# Listening. A small WebSocket client, since Blender's Python has none. The only
# things it ever sends are the opening handshake and the replies to pings that
# the WebSocket rules ask for. It has no way to send a bridge message.

MAX_FRAME = 1 << 20


class Listener:
    """Keeps the latest /gripper/state from the bridge. Reconnects by itself."""

    def __init__(self, address=BRIDGE):
        self.address = address
        self.state = None          # (amount, holding, moving, ready), as reported
        self.connected = False
        self.last_state = 0.0      # when the last gripper state came
        self._quit = threading.Event()
        self._sock = None
        self._buf = b""
        self._thread = threading.Thread(target=self._run, name="gripper-live", daemon=True)
        self._thread.start()

    def hearing(self):
        return self.connected and time.monotonic() - self.last_state < 1.0

    def close(self):
        self._quit.set()
        sock = self._sock
        if sock is not None:
            try:
                sock.shutdown(socket.SHUT_RDWR)   # wakes the thread
            except OSError:
                pass
        self._thread.join(timeout=2)

    def _run(self):
        while not self._quit.is_set():
            try:
                with socket.create_connection(self.address, timeout=2) as sock:
                    self._sock, self._buf = sock, b""
                    self._handshake()
                    self.connected = True
                    while not self._quit.is_set():
                        text = self._message()
                        if text is not None:
                            self._take(text)
            except (OSError, ValueError):
                pass   # not running, closed, or not a WebSocket. Try again below.
            finally:
                self.connected = False
                self._sock = None
            self._quit.wait(1.0)

    def _take(self, text):
        try:
            msg = json.loads(text)
            if msg["address"] != "/gripper/state":
                return
            amount, holding, moving, ready = msg["args"][:4]
            self.state = (float(amount), bool(holding), bool(moving), bool(ready))
        except (ValueError, KeyError, TypeError):
            return
        self.last_state = time.monotonic()

    def _read(self, n):
        while len(self._buf) < n:
            chunk = self._sock.recv(65536)
            if not chunk:
                raise OSError("the bridge closed the connection")
            self._buf += chunk
        data, self._buf = self._buf[:n], self._buf[n:]
        return data

    def _handshake(self):
        key = base64.b64encode(os.urandom(16)).decode()
        self._sock.sendall((
            "GET /ws HTTP/1.1\r\n"
            f"Host: {self.address[0]}:{self.address[1]}\r\n"
            "Upgrade: websocket\r\nConnection: Upgrade\r\n"
            f"Sec-WebSocket-Key: {key}\r\nSec-WebSocket-Version: 13\r\n\r\n").encode())
        head = b""
        while not head.endswith(b"\r\n\r\n"):
            head += self._read(1)
            if len(head) > 16384:
                raise ValueError("not a WebSocket")
        if b" 101 " not in head.split(b"\r\n", 1)[0] + b" ":
            raise ValueError("not a WebSocket")

    def _message(self):
        """The next text message, or None for anything else."""
        first, second = self._read(2)
        size = second & 0x7F
        if size == 126:
            size = struct.unpack(">H", self._read(2))[0]
        elif size == 127:
            size = struct.unpack(">Q", self._read(8))[0]
        if size > MAX_FRAME or second & 0x80:
            raise ValueError("unexpected frame")
        data = self._read(size)
        kind = first & 0x0F
        if kind == 0x8:
            raise OSError("the bridge said goodbye")
        if kind == 0x9:
            self._pong(data)
        # The bridge's messages are short and come whole, so split ones are skipped.
        return data.decode("utf-8") if kind == 0x1 and first & 0x80 else None

    def _pong(self, data):
        mask = os.urandom(4)
        body = bytes(b ^ mask[i % 4] for i, b in enumerate(data[:125]))
        self._sock.sendall(bytes((0x8A, 0x80 | len(body))) + mask + body)


def to_amount(reported):
    """What to show for a reported amount, 0 open and 1 closed."""
    span = READS_CLOSED - READS_OPEN
    return max(0.0, min(1.0, (reported - READS_OPEN) / span))


# ---------------------------------------------------------------------------
# One timer moves the fingers, on Blender's main thread.

_KEY = "station_gripper_live"


class Live:
    def __init__(self):
        self.listener = None
        self.shown = None

    def start(self):
        if self.listener is None:
            self.listener = Listener()

    def stop(self):
        """Stop following. The fingers stay where they are."""
        listener, self.listener = self.listener, None
        if listener is not None:
            listener.close()

    def tick(self):
        s = self.listener
        hearing = s is not None and s.hearing()
        state = s.state if hearing else None
        if state is not None:
            body = bpy.data.objects.get(GRIPPER)
            amount = to_amount(state[0])
            if body is not None and abs(body["amount"] - amount) > 1e-4:
                body["amount"] = amount
                body.update_tag()   # tells Blender to move the fingers
        now = (s is not None, s is not None and s.connected, hearing, state)
        if now != self.shown:
            self.shown = now
            redraw()
        return 1.0 / RATE

    def status(self):
        s = self.listener
        if s is None:
            return "Not live", "The slider moves the fingers"
        if not s.connected:
            return "Not hearing the bridge", "Is it open on this computer?"
        if not s.hearing():
            return "The bridge reports no gripper", "Is one set up and switched on?"
        amount, holding, moving, ready = s.state
        doing = "holding an object" if holding else "moving" if moving else "still" if ready else "not ready"
        return f"Live: {doing}", f"The bridge reports {amount:.2f}"


def live():
    return bpy.app.driver_namespace.get(_KEY)


def redraw():
    for window in bpy.context.window_manager.windows:
        for area in window.screen.areas:
            if area.type in {"VIEW_3D", "PROPERTIES"}:
                area.tag_redraw()


def _tick():
    obj = live()
    if obj is None:
        return None
    try:
        return obj.tick()
    except Exception as e:   # keep the timer, and say what went wrong
        print(f"Gripper live: {e!r}")
        return 1.0


class STATION_OT_gripper_live(bpy.types.Operator):
    bl_idname = "station.gripper_live"
    bl_label = "Show live"
    bl_description = "Make the fingers follow the real gripper, as the bridge reports it. Only reads, never moves the robot"

    def execute(self, context):
        obj = live()
        if obj.listener is None:
            obj.start()
        else:
            obj.stop()
        redraw()
        return {"FINISHED"}


class STATION_PT_gripper(bpy.types.Panel):
    bl_label = "Gripper"
    bl_space_type = "VIEW_3D"
    bl_region_type = "UI"
    bl_category = "Gripper"

    def draw(self, context):
        layout = self.layout
        body = bpy.data.objects.get(GRIPPER)
        obj = live()
        if body is None or obj is None:
            layout.label(text=f"No object named {GRIPPER} in this file")
            return
        on = obj.listener is not None
        row = layout.row()
        row.enabled = not on   # while live, the real gripper sets it
        row.prop(body, '["amount"]', text="Amount (1 is closed)", slider=True)
        layout.label(text=f"Opening {body['opening_mm']:.0f} mm")
        layout.operator(STATION_OT_gripper_live.bl_idname, text="Stop live" if on else "Show live",
                        depress=on, icon="PAUSE" if on else "PLAY")
        for line in obj.status():
            layout.label(text=line)


# ---------------------------------------------------------------------------
# Running the script again replaces the last run.

CLASSES = (STATION_OT_gripper_live, STATION_PT_gripper)


def register():
    old = bpy.app.driver_namespace.pop(_KEY, None)
    if old is not None:
        old.shutdown()

    obj = Live()

    def shutdown():
        obj.stop()
        if bpy.app.timers.is_registered(_tick):
            bpy.app.timers.unregister(_tick)
        for cls in reversed(CLASSES):
            try:
                bpy.utils.unregister_class(cls)
            except RuntimeError:
                pass

    obj.shutdown = shutdown
    for cls in CLASSES:
        bpy.utils.register_class(cls)
    bpy.app.driver_namespace[_KEY] = obj
    bpy.app.timers.register(_tick, first_interval=0.1, persistent=True)


if __name__ == "__main__":
    register()
