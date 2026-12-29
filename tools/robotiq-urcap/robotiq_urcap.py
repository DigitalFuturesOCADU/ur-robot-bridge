"""Talk to a Robotiq 2F gripper on a UR robot, over the Robotiq Grippers URCap.

Plain Python, no other files or packages needed. This is the part of our Blender
extension that is not about Blender.

    python3 robotiq_urcap.py 127.0.0.1              show the gripper's state
    python3 robotiq_urcap.py 127.0.0.1 1.0          close it, and wait
    python3 robotiq_urcap.py 127.0.0.1 0.0          open it, and wait

The second and third move the gripper. Activate it on the pendant first.

The URCap listens on the robot controller, port 63352. This connection is
separate from the arm's (RTDE, or the script ports), so both work at once.
"""

import socket
import sys
import time

PORT = 63352

# What 0 and 255 stand for on a 2F-140, from Robotiq's manual. We map linearly
# between them. A 2F-85 has other numbers.
SPEED_CM_S = (3.0, 25.0)
FORCE_N = (10.0, 125.0)

# How high this example lets them go. Our course uses the same caps.
MAX_SPEED_CM_S = 10.0
MAX_FORCE_N = 40.0


def register(value, low, high):
    return max(0, min(255, round((value - low) / (high - low) * 255)))


def move_command(amount, speed=MAX_SPEED_CM_S, force=MAX_FORCE_N):
    """The line that moves the fingers. amount is 0 open to 1 closed."""
    pos = round(max(0.0, min(1.0, amount)) * 255)
    spe = register(min(speed, MAX_SPEED_CM_S), *SPEED_CM_S)
    grip = register(min(force, MAX_FORCE_N), *FORCE_N)
    return f"SET POS {pos} SPE {spe} FOR {grip} GTO 1"


class Gripper:
    def __init__(self, host, port=PORT, timeout=1.0):
        self.sock = socket.create_connection((host, port), timeout)

    def close(self):
        self.sock.close()

    def get(self, name):
        """Read one value. None when no gripper answers, which the URCap reports as "?"."""
        self.sock.sendall(f"GET {name}\n".encode())
        reply = b""
        while not reply.endswith(b"\n"):
            reply += self._read(1)
        words = reply.decode().split()
        return int(words[1]) if len(words) == 2 and words[1].isdigit() else None

    def set(self, line):
        """Send a SET line. The reply is "ack" with NO line ending, so read exactly three bytes."""
        self.sock.sendall(line.encode() + b"\n")
        reply = b""
        while len(reply) < 3:
            reply += self._read(3 - len(reply))
        if reply != b"ack":
            raise OSError(f"The gripper did not take a command: {reply!r}")

    def _read(self, n):
        data = self.sock.recv(n)
        if not data:
            raise OSError("The gripper connection was closed")
        return data

    def ready(self):
        """Activated. Check this before sending a move: the URCap also says "ack" to
        a move it cannot do yet, and then makes that move once it is activated."""
        return self.get("STA") == 3

    def moving(self):
        """OBJ is also 0 before the first move after activation, so GTO has to be 1 too."""
        return self.get("GTO") == 1 and self.get("OBJ") == 0

    def state(self):
        obj, pos = self.get("OBJ"), self.get("POS")
        return {
            "ready": self.ready(),
            "amount": None if pos is None else pos / 255,   # a closed 2F-140 reads about 0.9
            "moving": self.moving(),
            "holding": obj in (1, 2),                       # stopped on an object
        }

    def move(self, amount, speed=MAX_SPEED_CM_S, force=MAX_FORCE_N):
        """Start a move. For live control, call this each time the value changes."""
        if not self.ready():
            raise OSError("The gripper is not activated. Activate it on the pendant")
        self.set(move_command(amount, speed, force))

    def hold(self):
        """Stop moving fingers where they are. A grip on an object is left alone."""
        if self.moving():
            self.set(f"SET POS {self.get('POS')} GTO 1")

    def wait(self, amount, timeout=10.0):
        """Wait until the fingers arrive or meet an object. True if they did.

        OBJ still shows the last move for a moment, so first wait for PRE, the
        position the gripper says it was asked for.
        """
        wanted, end = round(max(0.0, min(1.0, amount)) * 255), time.monotonic() + timeout
        while self.get("PRE") != wanted and time.monotonic() < end:
            time.sleep(0.02)
        time.sleep(0.1)
        while self.get("OBJ") == 0 and time.monotonic() < end:
            time.sleep(0.02)
        return time.monotonic() < end


if __name__ == "__main__":
    if not 2 <= len(sys.argv) <= 3:
        sys.exit(__doc__)
    gripper = Gripper(sys.argv[1])
    try:
        if len(sys.argv) == 3:
            amount = float(sys.argv[2])
            gripper.move(amount)
            print("Arrived" if gripper.wait(amount) else "Did not finish")
        print(gripper.state())
    except OSError as e:
        sys.exit(str(e))
    finally:
        gripper.close()
