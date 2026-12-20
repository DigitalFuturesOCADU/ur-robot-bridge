"""A stand-in gripper for URSim, so pendant programs with gripper steps run.

URSim has no gripper. Robotiq's URCap looks for one on the robot's tool
connector, finds nothing, and then a gripper step can be neither saved nor
run. This stands in for a Robotiq 2F gripper on that connector: a pretend
serial port, answering the URCap the way a gripper does (Modbus RTU, slave 9).

    python3 ursim_gripper.py      run until URSim stops

ursim.sh and ursim.ps1 start it inside the URSim container with `docker exec`.
It is not Robotiq's software and holds none of it. It talks only to the
URCap's driver, inside the container.

What it does: it activates when asked, and its position moves to where it is
sent, at a speed set by the speed asked for. What it does not do: hold
anything. It never meets an object, so it always closes all the way and
reports no object. It has no force, no current and no faults, and nothing
shows it in URSim's 3D view. The real gripper needs a check on the arm.
"""

from __future__ import annotations

import fcntl
import os
import pty
import select
import struct
import sys
import time
import tty

PORT = "/dev/ttyTool"  # where the URCap's driver looks for the tool connector
LOCK = "/tmp/ursim_gripper.lock"
SLAVE_ID = 9  # a Robotiq gripper's id as shipped

# What the driver reads to tell a gripper is there, found by watching it ask:
# three registers of firmware name at 500, the year it was made at 514.
# GC3 is the 2F gripper's firmware, and 1.7.0 the version URCap 3.48.0 carries.
IDENTITY = {500: 0x4743, 501: 0x3301, 502: 0x0700, 514: 2026}
COMMAND = 1000  # three registers the driver writes: action, position, speed and force
STATUS = 2000  # three registers the driver reads: status, fault, position, current

# Position counts as the gripper reports them, and the 2F-140's finger speed
# and stroke from Robotiq's manual (2F-85 & 2F-140 for Universal Robots,
# revision 2026/03/17, table 5-1).
OPEN, CLOSED = 3, 230
STROKE_MM = 140.0
SPEED_MM_S = (30.0, 250.0)
ACTIVATION_S = 2.0


def crc16(data: bytes) -> bytes:
    """Modbus RTU's checksum, low byte first."""
    crc = 0xFFFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = (crc >> 1) ^ 0xA001 if crc & 1 else crc >> 1
    return struct.pack("<H", crc)


class Gripper:
    """The gripper's registers, and fingers that move over time."""

    def __init__(self) -> None:
        self.registers: dict[int, int] = dict(IDENTITY)
        self.position = float(OPEN)
        self.clock = 0.0  # seconds this gripper has run
        self.activated_at: float | None = None
        self.active = False
        self.step(0.0)

    def step(self, dt: float) -> None:
        """Move the fingers for dt seconds, then write the status registers."""
        self.clock += dt
        action = self.registers.get(COMMAND, 0) >> 8
        activate, go = action & 1, (action >> 3) & 1
        wanted = self.registers.get(COMMAND + 1, 0) & 0xFF
        speed = self.registers.get(COMMAND + 2, 0) >> 8

        if not activate:
            self.activated_at, self.active = None, False
        elif self.activated_at is None:
            self.activated_at = self.clock  # activation takes a moment, as on the gripper
        if self.activated_at is not None and self.clock - self.activated_at >= ACTIVATION_S:
            self.active = True

        moving = False
        if self.active and go:
            target = min(max(wanted, OPEN), CLOSED)
            mm_s = SPEED_MM_S[0] + (SPEED_MM_S[1] - SPEED_MM_S[0]) * speed / 255
            reach = mm_s / STROKE_MM * (CLOSED - OPEN) * dt  # counts it can travel in dt
            gap = target - self.position
            self.position += max(-reach, min(reach, gap))
            moving = abs(target - self.position) > 0.5

        state = 3 if self.active else (1 if activate else 0)
        # 3 means "at the position asked for, with no object". Nothing is ever held.
        found = 3 if self.active and go and not moving else 0
        status = activate | (go << 3) | (state << 4) | (found << 6)
        self.registers[STATUS] = status << 8
        self.registers[STATUS + 1] = wanted  # no fault, and the position asked for
        self.registers[STATUS + 2] = round(self.position) << 8  # position, and no current

    def read(self, start: int, count: int) -> bytes:
        return b"".join(struct.pack(">H", self.registers.get(start + i, 0)) for i in range(count))

    def write(self, start: int, values: bytes) -> None:
        for i in range(len(values) // 2):
            self.registers[start + i] = struct.unpack(">H", values[2 * i:2 * i + 2])[0]
        self.step(0.0)  # so the status shows the new command at once


def frame_length(data: bytes) -> int | None:
    """How long the request starting data is, or None when more bytes are needed."""
    if len(data) < 2:
        return None
    function = data[1]
    if function == 16:  # write registers
        return 9 + data[6] if len(data) >= 7 else None
    if function == 23:  # read and write registers
        return 13 + data[10] if len(data) >= 11 else None
    return 8  # read registers, write one register, and anything else


def answer(gripper: Gripper, frame: bytes) -> bytes | None:
    """The gripper's reply to one request, or None when it is not for this gripper."""
    if len(frame) < 8 or crc16(frame[:-2]) != frame[-2:] or frame[0] != SLAVE_ID:
        return None  # the driver also asks for other ids. A missing gripper says nothing.
    function = frame[1]
    if function in (3, 4):
        start, count = struct.unpack(">HH", frame[2:6])
        body = gripper.read(start, count)
        reply = bytes([SLAVE_ID, function, len(body)]) + body
    elif function == 6:
        gripper.write(struct.unpack(">H", frame[2:4])[0], frame[4:6])
        reply = frame[:6]
    elif function == 16:
        gripper.write(struct.unpack(">H", frame[2:4])[0], frame[7:-2])
        reply = frame[:6]
    elif function == 23:
        read_start, read_count, write_start = struct.unpack(">HHH", frame[2:8])
        gripper.write(write_start, frame[11:-2])
        body = gripper.read(read_start, read_count)
        reply = bytes([SLAVE_ID, function, len(body)]) + body
    else:
        reply = bytes([SLAVE_ID, function | 0x80, 1])  # not a request a gripper knows
    return reply + crc16(reply)


def run() -> None:
    lock = open(LOCK, "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return  # already running
    master, slave = pty.openpty()
    tty.setraw(slave)
    if os.path.islink(PORT) or os.path.exists(PORT):
        os.unlink(PORT)
    os.symlink(os.ttyname(slave), PORT)

    gripper = Gripper()
    waiting = b""
    last = time.monotonic()
    while True:
        ready, _, _ = select.select([master], [], [], 0.05)
        now = time.monotonic()
        gripper.step(now - last)
        last = now
        if not ready:
            waiting = b""  # a pause ends a Modbus frame
            continue
        try:
            waiting += os.read(master, 256)
        except OSError:
            time.sleep(0.2)  # the driver closed the port, and will open it again
            continue
        while (length := frame_length(waiting)) is not None and len(waiting) >= length:
            frame, waiting = waiting[:length], waiting[length:]
            reply = answer(gripper, frame)
            if reply is not None:
                os.write(master, reply)


if __name__ == "__main__":
    if sys.argv[1:]:
        sys.exit(__doc__)
    run()
