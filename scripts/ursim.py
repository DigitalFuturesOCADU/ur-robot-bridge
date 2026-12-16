"""Start and stop URSim in Docker for testing the bridge without an arm.

    uv run python scripts/ursim.py up       # start URSim, power on, release brakes
    uv run python scripts/ursim.py status
    uv run python scripts/ursim.py home     # move URSim's tool to the middle of the box
    uv run python scripts/ursim.py unstop   # clear a protective stop
    uv run python scripts/ursim.py down     # stop and remove the container

Works on macOS and Windows with Docker Desktop. On Apple Silicon, URSim runs
under amd64 emulation and takes about a minute to start.

The pendant is at http://localhost:6080/vnc.html. Files live in ursim/ next to
this repo's root, and that folder is not committed:

    ursim/programs/   PolyScope programs and the installation. Kept between runs,
                      so the safety confirmation and TCP are set once.
    ursim/urcaps/     URCaps to load. Put .urcap files here. They are copied to
                      .jar, which is the name URSim looks for.

All ports are bound to 127.0.0.1 only.
"""

from __future__ import annotations

import argparse
import shutil
import socket
import subprocess
import sys
import time
from pathlib import Path

IMAGE = "universalrobots/ursim_e-series:5.26"
NAME = "ursim"
MODEL = "UR10"
ROOT = Path(__file__).resolve().parent.parent / "ursim"
PROGRAMS = ROOT / "programs"
URCAPS = ROOT / "urcaps"
PORTS = ["6080", "29999", "30001-30004", "63352"]
DASHBOARD = ("127.0.0.1", 29999)
SCRIPT_PORT = ("127.0.0.1", 30002)  # URSim on this machine only
# The middle of the example config's workspace box, with the example config's
# tool orientation, so the bridge does not need to turn the tool at the start.
HOME = (0.0, -0.65, 0.4, 3.1416, 0.0, 0.0)


def docker(*args: str, check: bool = True, capture: bool = False) -> subprocess.CompletedProcess:
    exe = shutil.which("docker")
    if exe is None:
        sys.exit("Docker was not found. Install Docker Desktop and start it.")
    return subprocess.run([exe, *args], check=check, text=True, capture_output=capture)


def container_state() -> str | None:
    r = docker("inspect", "-f", "{{.State.Status}}", NAME, check=False, capture=True)
    return r.stdout.strip() if r.returncode == 0 else None


def seed_programs() -> None:
    """Copy URSim's default programs folder out of the image the first time."""
    if PROGRAMS.exists() and any(PROGRAMS.iterdir()):
        return
    print("Copying URSim's default programs folder (first run only)")
    PROGRAMS.mkdir(parents=True, exist_ok=True)
    tmp = f"{NAME}-seed"
    docker("rm", "-f", tmp, check=False, capture=True)
    docker("create", "--name", tmp, "--platform", "linux/amd64", "-e", f"ROBOT_MODEL={MODEL}", IMAGE, capture=True)
    try:
        docker("cp", f"{tmp}:/ursim/programs.{MODEL}/.", str(PROGRAMS))
    finally:
        docker("rm", "-f", tmp, check=False, capture=True)


def prepare_urcaps() -> None:
    URCAPS.mkdir(parents=True, exist_ok=True)
    for urcap in URCAPS.glob("*.urcap"):
        jar = urcap.with_suffix(".jar")
        if not jar.exists():
            shutil.copyfile(urcap, jar)
            print(f"Prepared URCap {urcap.name}")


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
    sys.exit(f"URSim did not answer on port {DASHBOARD[1]} within {seconds:.0f} s. Check `docker logs {NAME}`.")


def wait_for_mode(mode: str, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        current = dashboard("robotmode")
        if current.endswith(mode) or current.endswith("RUNNING"):
            return True
        time.sleep(1.0)
    return False


def up(args: argparse.Namespace) -> None:
    state = container_state()
    if state == "running":
        print("URSim is already running")
    else:
        if state is not None:
            docker("rm", "-f", NAME, capture=True)
        seed_programs()
        prepare_urcaps()
        cmd = [
            "run", "-d", "--name", NAME, "--platform", "linux/amd64",
            "-e", f"ROBOT_MODEL={MODEL}",
            "-v", f"{PROGRAMS}:/ursim/programs.{MODEL}",
            "-v", f"{URCAPS}:/urcaps",
        ]
        for p in PORTS:
            cmd += ["-p", f"127.0.0.1:{p}:{p}"]
        docker(*cmd, IMAGE, capture=True)
        print("Starting URSim. This can take a minute under emulation.")
    wait_for_dashboard(180)
    print("Pendant: http://localhost:6080/vnc.html?autoconnect=true&resize=scale")
    if args.no_power:
        return
    if dashboard("robotmode").endswith("RUNNING"):
        print("URSim is running with brakes released")
        return
    print(dashboard("power on"))
    if not wait_for_mode("IDLE", 60):
        print("URSim did not reach IDLE. If the pendant asks to confirm the safety configuration, do that once and run `up` again.")
        return
    print(dashboard("brake release"))
    if wait_for_mode("RUNNING", 60):
        print("URSim is running with brakes released")
    else:
        print("Brakes did not release. Check the pendant.")


def down(_args: argparse.Namespace) -> None:
    if container_state() is None:
        print("URSim is not running")
        return
    try:
        dashboard("power off")
    except OSError:
        pass
    docker("rm", "-f", NAME, capture=True)
    print("URSim stopped")


def status(_args: argparse.Namespace) -> None:
    state = container_state()
    print(f"Container: {state or 'not created'}")
    if state != "running":
        return
    try:
        for c in ("robotmode", "safetystatus", "is in remote control", "get loaded program"):
            print(f"{c}: {dashboard(c)}")
    except OSError as e:
        print(f"Dashboard not answering yet: {e}")


def home(_args: argparse.Namespace) -> None:
    """Move URSim's tool to HOME with a joint move. For the simulator only.

    This is test setup and does not go through the bridge. On the real arm,
    move the tool with the teach pendant instead.
    """
    if not dashboard("robotmode").endswith("RUNNING"):
        sys.exit("URSim is not running with brakes released. Run `up` first.")
    if not dashboard("safetystatus").endswith("NORMAL"):
        sys.exit("URSim is stopped. Clear it on the pendant or with `unstop`, then try again.")
    pose = ", ".join(f"{v:.4f}" for v in HOME)
    # Ask for the solution with wrist 3 near 0, so repeated runs do not wind the
    # wrist toward its joint limit.
    script = (
        "def bridge_home():\n"
        "  q = get_actual_joint_positions()\n"
        "  near = [q[0], q[1], q[2], q[3], q[4], 0.0]\n"
        f"  movej(get_inverse_kin(p[{pose}], qnear=near), a=0.8, v=0.4)\n"
        "end\n"
    )
    with socket.create_connection(SCRIPT_PORT, timeout=5.0) as s:
        s.sendall(script.encode())
    time.sleep(1.0)
    deadline = time.monotonic() + 30
    while time.monotonic() < deadline and dashboard("running").endswith("true"):
        time.sleep(0.5)
    if not dashboard("safetystatus").endswith("NORMAL"):
        sys.exit(f"The move ended in a stop: {dashboard('safetystatus')}. See the pendant.")
    x, y, z = (v * 100 for v in HOME[:3])
    print(f"Moved to x {x:.1f} y {y:.1f} z {z:.1f} cm, tool pointing down")


def unstop(_args: argparse.Namespace) -> None:
    """Clear a protective stop in URSim. The controller needs 5 s after the stop."""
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


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    p_up = sub.add_parser("up", help="start URSim, power on and release brakes")
    p_up.add_argument("--no-power", action="store_true", help="start the container only")
    p_up.set_defaults(func=up)
    sub.add_parser("down", help="stop and remove the container").set_defaults(func=down)
    sub.add_parser("status", help="show container and robot state").set_defaults(func=status)
    sub.add_parser("home", help="move URSim's tool to the middle of the box").set_defaults(func=home)
    sub.add_parser("unstop", help="clear a protective stop in URSim").set_defaults(func=unstop)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
