"""Send points one at a time: a Python sender for ur-robot-bridge.

Sends each point in POINTS as a /move over OSC. The arm goes there in a
straight line and stops. The script waits for the bridge to say "Arrived"
before it sends the next point, and prints every /status it gets.

    uv run --with python-osc python send_points.py

Points are in centimetres in the robot's base frame, the same axes as the
pendant's Base view. The pendant shows millimetres, so divide by 10.
"""

import threading
import time

from pythonosc.dispatcher import Dispatcher
from pythonosc.osc_server import ThreadingOSCUDPServer
from pythonosc.udp_client import SimpleUDPClient

BRIDGE = ("127.0.0.1", 9000)   # the bridge listens here
REPLIES = ("127.0.0.1", 9001)  # and answers here

# x, y, z in cm. Keep them inside the box the bridge window shows.
POINTS = [
    (0, -65, 40),
    (20, -60, 35),
    (-20, -70, 45),
    (0, -65, 40),
]
SPEED = 0.2          # share of the 25 cm/s cap, so 5 cm/s
TIMEOUT_S = 60       # give up on a point after this long

# The listener runs in its own threads, so it hands news to the main
# thread through these two Events, which are safe to share between threads.
arrived = threading.Event()
failed = threading.Event()


def on_status(address, text, *rest):
    print("bridge:", text)
    if text.startswith("Arrived"):
        arrived.set()
    elif text.startswith(("Cannot", "Error", "Stopped")):
        failed.set()


def start_listener():
    dispatcher = Dispatcher()
    dispatcher.map("/status", on_status)
    # /state comes 30 times a second. This script does not need it.
    try:
        server = ThreadingOSCUDPServer(REPLIES, dispatcher)
    except OSError:
        raise SystemExit(f"Port {REPLIES[1]} is in use. Close the other program listening for the bridge, then try again.")
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server


def main():
    server = start_listener()
    bridge = SimpleUDPClient(*BRIDGE)
    try:
        for x, y, z in POINTS:
            arrived.clear()
            failed.clear()
            print(f"Sending /move to {x}, {y}, {z} cm")
            # OSC numbers go as floats. x y z, then yaw 0, then the speed.
            bridge.send_message("/move", [float(x), float(y), float(z), 0.0, SPEED])
            start = time.monotonic()
            while not arrived.is_set():
                if failed.is_set():
                    raise SystemExit("The bridge did not take the move. Stopping here.")
                if time.monotonic() - start > TIMEOUT_S:
                    raise SystemExit("No Arrived in time. Is the bridge open?")
                time.sleep(0.05)
            time.sleep(0.5)   # a short rest at each point
        print("Done.")
    except KeyboardInterrupt:
        bridge.send_message("/stop", [])
        print("\nSent /stop.")
    finally:
        server.shutdown()


if __name__ == "__main__":
    main()
