"""The part of the URSim kit that runs inside Docker, with URSim's own Python.

ursim.sh and ursim.ps1 call it with `docker exec`, so the computer needs
nothing but Docker Desktop. It talks only to URSim, on its own ports, from
inside the container.

    python3 ursim_helper.py setup <arm.toml>   get URSim ready for the bridge
    python3 ursim_helper.py home <arm.toml>    move the tool to the middle of the box
    python3 ursim_helper.py unstop             clear a protective stop
    python3 ursim_helper.py status             robot mode and safety status

Setup waits for a person to confirm the safety configuration on the
simulated pendant, once, as on a real arm. It never confirms it itself. Then
it sets the TCP from the config and the gripper's payload, hands the tool
connector to Robotiq's URCap when the kit has a gripper for it, powers on, releases
the brakes and moves the tool into the box. It leaves the safety settings as
URSim has them.
"""

from __future__ import annotations

import gzip
import math
import re
import socket
import sys
import time
import tomllib
from pathlib import Path

DASHBOARD = ("127.0.0.1", 29999)
SCRIPT_PORT = ("127.0.0.1", 30002)
INSTALLATION = Path("/ursim/programs/default.installation")
WAIT_FOR_CONFIRMATION_S = 15 * 60
URCAP_SOCKET = ("127.0.0.1", 63352)  # Robotiq's URCap, when the kit has loaded it

# The Robotiq 2F-140 on the wrist, with its coupling: 1013 g, centre of mass
# 75.5 mm from the tool flange along z. From Robotiq's "2F-85 & 2F-140
# Instruction Manual for Universal Robots", revision 2026/03/17, section 5.2.3
# (Center of mass, tool center point and moment of inertia). It is the gripper
# alone. Anything the gripper holds adds to it.
GRIPPER_MASS_KG = 1.013
GRIPPER_CENTRE_OF_MASS_M = (0.0, 0.0, 0.0755)

# What the pendant saves for Installation > General > Tool I/O > Controlled by
# Robotiq_Grippers, with URCap 3.48.0. The lab's arms are set the same way
# (docs/LAB_SETUP.md), and the URCap looks for a gripper on the tool connector
# only when it is. The kit sets it when its stand-in gripper is there to answer.
URCAPS = Path("/urcaps")
STAND_IN = Path(__file__).with_name("ursim_gripper.py")
TOOL_IO_FREE = "<ResourceControlSettings/>"
TOOL_IO_ROBOTIQ = (
    "<ResourceControlSettings>\n"
    '    <Resource ResourceId="ToolIOInterfaceControllable" '
    'ControllerId="com.robotiq.urcap.gripper:com.robotiq.grippers.infra.resource.ControllableResourceModelHandler" '
    'ControllerDisplayName="Robotiq_Grippers" ControllerVendorName="Robotiq Inc."/>\n'
    "  </ResourceControlSettings>"
)


def read_config(path: str) -> dict:
    with open(path, "rb") as f:
        return tomllib.load(f)


def tcp_in_metres(config: dict) -> list[float]:
    """The config's TCP, in cm and degrees, as URSim stores it: metres and radians."""
    x, y, z, rx, ry, rz = config["tool"]["tcp_offset"]
    return [x / 100, y / 100, z / 100, math.radians(rx), math.radians(ry), math.radians(rz)]


def read_installation() -> str:
    return gzip.decompress(INSTALLATION.read_bytes()).decode("utf-8")


def safety_confirmed() -> bool:
    try:
        return "verified = true" in read_installation()
    except (OSError, EOFError):
        return False  # PolyScope is writing it


def set_tcp(config_path: str) -> bool:
    """Write the config's TCP into URSim's installation as its active TCP.
    Returns True when it changed."""
    text = read_installation()
    active = re.search(r'<TCPSettings activePose="([^"]*)"', text)
    tcp = active and re.compile(r'(<tcp [^>]*name="' + re.escape(active.group(1)) + r'" offset=")([^"]*)(")')
    if not tcp or not tcp.search(text):
        sys.exit("The installation has no active TCP. Stop URSim, delete its folder, and start again.")
    wanted = ", ".join(_number(v) for v in tcp_in_metres(read_config(config_path)))
    if _same(tcp.search(text).group(2), wanted):
        return False
    text = tcp.sub(lambda m: m.group(1) + wanted + m.group(3), text, count=1)
    INSTALLATION.write_bytes(gzip.compress(text.encode("utf-8")))
    print(f"Set the TCP to {_tcp_text(wanted)}, to match the bridge")
    return True


def set_payload() -> bool:
    """Write the gripper's mass and centre of mass into URSim's installation as
    its payload, when the payload is still URSim's empty one. A payload someone
    has set on the pendant is left alone. Returns True when it changed."""
    text = read_installation()
    payload = re.compile(r'(<Payload [^>]*\bmass=")([^"]*)("[^>]*\bcenterOfGravity=")([^"]*)(")')
    found = None
    for m in payload.finditer(text):
        if 'defaultPayload="true"' in m.group(0):
            found = m
    if found is None or float(found.group(2)) != 0.0:
        return False
    centre = ", ".join(_number(v) for v in GRIPPER_CENTRE_OF_MASS_M)
    new = found.group(1) + _number(GRIPPER_MASS_KG) + found.group(3) + centre + found.group(5)
    text = text[:found.start()] + new + text[found.end():]
    INSTALLATION.write_bytes(gzip.compress(text.encode("utf-8")))
    print(f"Set the payload to the gripper's: {GRIPPER_MASS_KG:.3f} kg, "
          f"centre {GRIPPER_CENTRE_OF_MASS_M[2] * 1000:.1f} mm along z")
    return True


def urcap_loaded() -> bool:
    return any(URCAPS.glob("Robotiq_Grippers*.jar"))


def has_gripper() -> bool:
    """Robotiq's URCap is loaded and the kit's stand-in gripper is beside this
    file. The developers' script loads the URCap with no gripper."""
    return urcap_loaded() and STAND_IN.exists()


def set_tool_io() -> bool:
    """Hand the tool connector to Robotiq's URCap, when the kit has a gripper
    for it to find and nothing controls the connector yet. Returns True when it
    changed."""
    text = read_installation()
    if not has_gripper() or TOOL_IO_FREE not in text:
        return False
    INSTALLATION.write_bytes(gzip.compress(text.replace(TOOL_IO_FREE, TOOL_IO_ROBOTIQ, 1).encode("utf-8")))
    print("Set Tool I/O to be controlled by Robotiq_Grippers, as on the lab's arms")
    return True


def _number(v: float) -> str:
    return repr(round(v, 6) + 0.0)


def _same(a: str, b: str) -> bool:
    return all(abs(float(p) - float(q)) < 1e-6 for p, q in zip(a.split(","), b.split(",")))


def _tcp_text(offset: str) -> str:
    x, y, z = (float(v) * 1000 for v in offset.split(",")[:3])
    return f"x {x:.0f} y {y:.0f} z {z:.0f} mm"


def dashboard(command: str, timeout: float = 5.0) -> str:
    with socket.create_connection(DASHBOARD, timeout=timeout) as s:
        f = s.makefile("rw", encoding="utf-8", newline="\n")
        f.readline()  # greeting
        f.write(command + "\n")
        f.flush()
        return f.readline().strip()


def wait_for_dashboard(seconds: float) -> None:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        try:
            dashboard("robotmode", timeout=2.0)
            return
        except OSError:
            time.sleep(2.0)
    sys.exit("URSim did not start. Run the script with `logs` to see why.")


def mode() -> str:
    return dashboard("robotmode").rsplit(" ", 1)[-1]


def ask_until(command: str, while_in: str, until: tuple[str, ...], seconds: float) -> bool:
    """Send a dashboard command until the robot reaches one of the modes. The
    pendant answers before it has reached URSim's controller, and a command
    sent in that gap is lost, so it is asked again while nothing has happened."""
    deadline = time.monotonic() + seconds
    asked = 0.0
    while time.monotonic() < deadline:
        now = mode()
        if now in until:
            return True
        if now == while_in and time.monotonic() - asked > 5.0:
            dashboard(command)
            asked = time.monotonic()
        time.sleep(1.0)
    return False


def setup(config_path: str) -> None:
    wait_for_dashboard(300)
    if not safety_confirmed():
        print()
        print("URSim needs its safety configuration confirmed, once. In the pendant:")
        print("  1. A window lists the safety limits. Press Confirm Safety Configuration at its bottom.")
        print("  2. Close the Getting Started window that comes next with its X, or leave it.")
        print("Waiting for that. This carries on by itself.")
        deadline = time.monotonic() + WAIT_FOR_CONFIRMATION_S
        while not safety_confirmed():
            if time.monotonic() > deadline:
                sys.exit("Gave up waiting. Confirm the safety configuration, then start the kit again.")
            time.sleep(2.0)
        print("Safety configuration confirmed")
    changed = set_tcp(config_path)
    changed = set_payload() or changed
    changed = set_tool_io() or changed
    if changed:
        dashboard("load installation default.installation")
        time.sleep(3.0)
    if mode() != "RUNNING":
        dashboard("close popup")
        if not ask_until("power on", while_in="POWER_OFF", until=("IDLE", "RUNNING"), seconds=120):
            sys.exit("URSim did not power on. Look at the pendant, then start the kit again.")
        if not ask_until("brake release", while_in="IDLE", until=("RUNNING",), seconds=90):
            sys.exit("The brakes did not release. Look at the pendant.")
    print("URSim is on, with the brakes released")
    home(config_path)
    if has_gripper():
        print("The simulated gripper is on the tool connector. Activate it on the pendant before a")
        print("program uses it: Installation > URCaps > Gripper > Activate.")


def home(config_path: str) -> None:
    """Move the tool to the middle of the config's box, pointing as the config
    says, with a joint move. URSim only: this does not go through the bridge."""
    config = read_config(config_path)
    lo, hi = config["limits"]["box_min"], config["limits"]["box_max"]
    middle = [(a + b) / 200 for a, b in zip(lo, hi)]
    orientation = [math.radians(v) for v in config["tool"]["orientation"]]
    if mode() != "RUNNING":
        sys.exit("URSim is not on with the brakes released. Start it again with up.")
    if not dashboard("safetystatus").endswith("NORMAL"):
        sys.exit("URSim is stopped. Run the kit with `unstop`, or clear it on the pendant.")
    pose = ", ".join(f"{v:.4f}" for v in middle + orientation)
    # Ask for the solution with wrist 3 near 0, so repeated runs do not wind
    # the wrist toward its joint limit.
    script = (
        "def kit_home():\n"
        "  q = get_actual_joint_positions()\n"
        "  near = [q[0], q[1], q[2], q[3], q[4], 0.0]\n"
        f"  movej(get_inverse_kin(p[{pose}], qnear=near), a=0.8, v=0.4)\n"
        "end\n"
    )
    with socket.create_connection(SCRIPT_PORT, timeout=5.0) as s:
        s.sendall(script.encode())
    time.sleep(1.0)
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline and dashboard("running").endswith("true"):
        time.sleep(0.5)
    if not dashboard("safetystatus").endswith("NORMAL"):
        sys.exit(f"The move ended in a stop ({dashboard('safetystatus')}). Look at the pendant.")
    x, y, z = (v * 100 for v in middle)
    print(f"Moved the tool to x {x:.0f} y {y:.0f} z {z:.0f} cm, the middle of the box")


def unstop() -> None:
    status = dashboard("safetystatus")
    if status.endswith("NORMAL"):
        print("URSim is not stopped")
        return
    if not status.endswith("PROTECTIVE_STOP"):
        sys.exit(f"{status}. Clear this one on the pendant.")
    print(dashboard("unlock protective stop"))
    deadline = time.monotonic() + 15
    while time.monotonic() < deadline and not dashboard("safetystatus").endswith("NORMAL"):
        time.sleep(1.0)
    dashboard("close safety popup")
    print(dashboard("safetystatus"))


def gripper_status() -> str:
    """What Robotiq's URCap says about the gripper, in a few words."""
    try:
        with socket.create_connection(URCAP_SOCKET, timeout=2.0) as s:
            s.settimeout(2.0)

            def get(name: str) -> str:
                s.sendall(f"GET {name}\n".encode())
                return s.recv(200).decode().strip().removeprefix(name).strip()

            if get("SID") in ("", "[]"):
                return "Robotiq's URCap is loaded, but no gripper answers it yet"
            return "simulated, activated" if get("STA") == "3" else "simulated, not activated yet"
    except OSError:
        return "none. Robotiq's URCap is not loaded"


def status() -> None:
    try:
        print(f"Robot: {mode()}")
        print(dashboard("safetystatus").replace("Safetystatus", "Safety"))
        print(f"Gripper: {gripper_status()}")
    except OSError:
        print("URSim is starting and not answering yet")


def main(argv: list[str]) -> None:
    match argv:
        case ["setup", config]:
            setup(config)
        case ["home", config]:
            home(config)
        case ["unstop"]:
            unstop()
        case ["status"]:
            status()
        case _:
            sys.exit(__doc__)


if __name__ == "__main__":
    main(sys.argv[1:])
