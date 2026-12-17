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
it sets the TCP from the config, powers on, releases the brakes and moves
the tool into the box.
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


def wait_for(modes: tuple[str, ...], seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if mode() in modes:
            return True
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
    if set_tcp(config_path):
        dashboard("load installation default.installation")
        time.sleep(3.0)
    if mode() != "RUNNING":
        dashboard("close popup")
        dashboard("power on")
        if not wait_for(("IDLE", "RUNNING"), 90):
            sys.exit("URSim did not power on. Look at the pendant, then start the kit again.")
        dashboard("brake release")
        if not wait_for(("RUNNING",), 90):
            sys.exit("The brakes did not release. Look at the pendant.")
    print("URSim is on, with the brakes released")
    home(config_path)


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


def status() -> None:
    try:
        print(f"Robot: {mode()}")
        print(dashboard("safetystatus").replace("Safetystatus", "Safety"))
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
