"""UR Robot Bridge starter for Python.

Change next_target() to make your own motion. Everything else talks to the
bridge over OSC, prints what the robot is doing, and stops the arm on Ctrl+C.

    uv run main.py

Nothing moves until you press Enter. Positions are in centimetres in the
robot's base frame.
"""

import math
import threading
import time

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

RATE = 30   # targets a second. The bridge wants 20 to 60


class Bridge:
    """Sends OSC to the bridge and keeps the latest messages it sends back.

    The bridge listens on UDP port 9000 and answers on 9001. The answers
    arrive on background threads, so everything they touch is behind a lock.
    """

    def __init__(self, host="127.0.0.1", send_port=9000, listen_port=9001):
        self._client = SimpleUDPClient(host, send_port)
        self._lock = threading.Lock()
        self._state = None       # latest /state as a dict
        self._status = ""        # latest /status text
        self._box = None         # latest /workspace: ((min x y z), (max x y z)) in cm
        self.box_arrived = threading.Event()

        dispatcher = Dispatcher()
        dispatcher.map("/state", self._on_state)
        dispatcher.map("/status", self._on_status)
        dispatcher.map("/workspace", self._on_workspace)
        try:
            self._server = ThreadingOSCUDPServer((host, listen_port), dispatcher)
        except OSError:
            raise SystemExit(f"Port {listen_port} is in use. Close the other program listening for the bridge.")
        threading.Thread(target=self._server.serve_forever, daemon=True).start()

    # Sending

    def send(self, address, *args):
        """Send one message. Numbers go as floats, text as text."""
        self._client.send_message(address, [float(a) if isinstance(a, (int, float)) else a for a in args])

    def close(self):
        self._server.shutdown()

    # The latest of each message, safe to read from the main thread

    @property
    def state(self):
        with self._lock:
            return self._state

    @property
    def status(self):
        with self._lock:
            return self._status

    @property
    def box(self):
        with self._lock:
            return self._box

    # Receiving, on the listener's threads

    def _on_state(self, address, x, y, z, mode, busy, yaw, tilt_x, tilt_y, *rest):
        with self._lock:
            self._state = {"x": x, "y": y, "z": z, "mode": mode, "busy": busy == 1,
                           "yaw": yaw, "tilt_x": tilt_x, "tilt_y": tilt_y}

    def _on_status(self, address, text, *rest):
        print("bridge:", text)
        with self._lock:
            self._status = text

    def _on_workspace(self, address, *args):
        with self._lock:
            self._box = (tuple(args[0:3]), tuple(args[3:6]))
        self.box_arrived.set()


# The working box in cm, ((min x y z), (max x y z)). main() fills it in from
# the bridge's answer before anything moves.
box = None


# Your motion goes here. Return (x, y, z) in cm, or None to send nothing, and
# the arm pauses a quarter of a second later. t is seconds since you pressed
# Enter. Keep points inside box: points outside are held at its nearest face.
#
# This one draws a slow circle in the middle of the box, once every 30 s.
def next_target(t):
    lo, hi = box
    centre = [(a + b) / 2 for a, b in zip(lo, hi)]
    radius = 0.3 * min(hi[0] - lo[0], hi[1] - lo[1])
    angle = 2 * math.pi * t / 30
    return (centre[0] + radius * math.cos(angle),
            centre[1] + radius * math.sin(angle),
            centre[2])


def wait_for_enter(bridge):
    """Nothing moves until the person presses Enter."""
    while True:
        time.sleep(0.2)   # let a /state arrive
        state = bridge.state
        if state and state["mode"] == "stopped":
            print("The arm is stopped. Type r and Enter to send /resume, or resume in the bridge's window.")
        answer = input("Press Enter to start driving. Ctrl+C stops the arm. ")
        if answer.strip().lower() == "r":
            bridge.send("/resume")
        else:
            return


def main():
    global box
    bridge = Bridge()
    driving = False
    try:
        bridge.send("/workspace")
        if not bridge.box_arrived.wait(3):
            raise SystemExit("No answer from the bridge. Is UR Robot Bridge open?")
        box = bridge.box
        lo, hi = box
        print(f"Box: x {lo[0]} to {hi[0]}, y {lo[1]} to {hi[1]}, z {lo[2]} to {hi[2]} cm")

        wait_for_enter(bridge)
        driving = True

        # If the first point is far from the tool, the bridge approaches it slowly.
        start = time.monotonic()
        tick = start
        last_print = 0
        while True:
            box = bridge.box   # the working area can change while running
            point = next_target(tick - start)
            if point is not None:
                bridge.send("/target", *point)

            state = bridge.state
            if state and tick - last_print >= 1:   # once a second is plenty
                last_print = tick
                print(f"{state['mode']:>8}  tool at {state['x']:.1f}, {state['y']:.1f}, {state['z']:.1f} cm")

            # Sleep until the next tick, so the rate stays steady.
            tick += 1 / RATE
            time.sleep(max(0, tick - time.monotonic()))
    except KeyboardInterrupt:
        if driving:
            bridge.send("/stop")
            print("\nSent /stop.")
    finally:
        bridge.close()


if __name__ == "__main__":
    main()
