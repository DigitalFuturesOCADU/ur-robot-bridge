"""Every motion command, arm or gripper, must go through the gates in limits.py."""

import re
from pathlib import Path

SRC = Path(__file__).resolve().parent.parent / "src" / "ur_robot_bridge"

# Driver motion methods, and ur_rtde's own names for motion calls.
MOTION_CALL = re.compile(
    r"\.(servo_l|servo_j|speed_l|speed_j|move_l|move_j|"
    r"servoL|servoJ|speedL|speedJ|moveL|moveJ|moveUntilContact|forceMode|"
    r"freedrive|teachMode|send_move|send_hold|send_activate)\s*\("
)

ALLOWED = {SRC / "limits.py", SRC / "driver" / "ur.py"}


def test_only_the_gate_sends_motion_commands():
    offenders = []
    for path in SRC.rglob("*.py"):
        if path in ALLOWED:
            continue
        for n, line in enumerate(path.read_text().splitlines(), 1):
            if MOTION_CALL.search(line) and not line.lstrip().startswith(("def ", "#")):
                offenders.append(f"{path.relative_to(SRC)}:{n}: {line.strip()}")
    assert not offenders, "Motion commands outside limits.py:\n" + "\n".join(offenders)
