"""Figure eight: stream /target from Python to ur-robot-bridge.

Asks the bridge for its working box, moves to the start of a slow figure
eight in the middle of the box, then streams /target 30 times a second along
it. Ctrl+C sends /stop.

    uv run --with python-osc python figure_eight.py

Positions are in centimetres in the robot's base frame.
"""

import math
import threading
import time

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

BRIDGE = ("127.0.0.1", 9000)   # the bridge listens here
REPLIES = ("127.0.0.1", 9001)  # and answers here

RATE = 30            # targets a second. The bridge wants 20 to 60
PERIOD_S = 30        # seconds for one full figure eight
SIZE = 0.35          # half the eight's width, as a share of the box

# The listener runs in its own threads. It keeps the latest messages here,
# behind a lock, and sets Events the main thread waits on.
lock = threading.Lock()
box = None                     # (min x y z, max x y z) in cm
got_box = threading.Event()
arrived = threading.Event()
failed = threading.Event()


def on_workspace(address, *args):
    global box
    with lock:
        box = (args[0:3], args[3:6])
    got_box.set()


def on_status(address, text, *rest):
    print("bridge:", text)
    if text.startswith("Arrived"):
        arrived.set()
    elif text.startswith(("Cannot", "Error", "Stopped")):
        failed.set()


def start_listener():
    dispatcher = Dispatcher()
    dispatcher.map("/workspace", on_workspace)
    dispatcher.map("/status", on_status)
    try:
        server = ThreadingOSCUDPServer(REPLIES, dispatcher)
    except OSError:
        raise SystemExit(f"Port {REPLIES[1]} is in use. Close the other program listening for the bridge, then try again.")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def figure_eight(t, lo, hi):
    """The point on the eight t seconds in, in cm. Flat, at the middle height."""
    centre = [(a + b) / 2 for a, b in zip(lo, hi)]
    half_x = SIZE * (hi[0] - lo[0])
    half_y = SIZE * (hi[1] - lo[1])
    angle = 2 * math.pi * t / PERIOD_S
    x = centre[0] + half_x * math.sin(angle)
    y = centre[1] + half_y * math.sin(2 * angle)   # twice as fast across: an eight
    return x, y, centre[2]


def wait_for(event, seconds, what):
    start = time.monotonic()
    while not event.is_set():
        if failed.is_set():
            raise SystemExit("The bridge said no. Stopping here.")
        if time.monotonic() - start > seconds:
            raise SystemExit(f"No {what} in time. Is the bridge open?")
        time.sleep(0.05)


def main():
    server = start_listener()
    bridge = SimpleUDPClient(*BRIDGE)
    try:
        # 1. Ask for the box. The answer comes back as /workspace.
        bridge.send_message("/workspace", [])
        wait_for(got_box, 3, "/workspace reply")
        with lock:
            lo, hi = box
        print(f"Box: x {lo[0]} to {hi[0]}, y {lo[1]} to {hi[1]}, z {lo[2]} to {hi[2]} cm")

        # 2. Go to the first point and wait there. A far first /target would
        #    also work, with a slow approach, but a /move is clearer.
        first = figure_eight(0, lo, hi)
        arrived.clear()
        bridge.send_message("/move", [float(v) for v in first])
        wait_for(arrived, 60, "Arrived")

        # 3. Stream at a steady rate. Sleep until each tick, not a fixed time,
        #    so the rate stays at RATE even when a loop takes longer.
        print("Streaming. Ctrl+C to stop.")
        start = time.monotonic()
        tick = start
        while True:
            x, y, z = figure_eight(tick - start, lo, hi)
            bridge.send_message("/target", [float(x), float(y), float(z)])
            if failed.is_set():
                raise SystemExit("The bridge stopped the arm. Stopping here.")
            tick += 1 / RATE
            time.sleep(max(0, tick - time.monotonic()))
    except KeyboardInterrupt:
        bridge.send_message("/stop", [])
        print("\nSent /stop.")
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
