"""Gripper steps added to an exported robot program, and the download that installs it.

Only the text of the program is checked here. The program itself was run on
URSim with the kit's stand-in gripper (tools/station-twin/README.md).
"""

import importlib.util
import re
import sys
import tomllib
import xml.dom.minidom
import zipfile
from pathlib import Path

import pytest

from ur_robot_bridge.config import parse_config
from ur_robot_bridge.gripper import MODELS, URCAP_PORT, GripperMove, to_registers

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
import build_site  # noqa: E402

SCRIPT = ROOT / "tools" / "station-twin" / "gripper_export.py"

# What Animaquina 0.1.0 writes for a path of three points.
PROGRAM = '''def pick():
  popup("Press OK to start program", "pick", blocking=True)
  movej([1.299572, -1.668186, 1.808510, -1.711121, -1.570796, 2.870369], a=1.4000, v=1.0500, r=0.000000)
  E_SPEED = 0
  movel(p[0.000000, -0.650000, 0.400000, 3.141593, 0.000000, 0.000000], a=0.2000, v=0.0500, r=0.000000)
  movel(p[0.100000, -0.650000, 0.280000, 3.141593, 0.000000, 0.000000], a=0.2000, v=0.0500, r=0.001000)
  movel(p[0.100000, -0.650000, 0.400000, 3.141593, 0.000000, 0.000000], a=0.2000, v=0.0500, r=0.001000)
  movej([1.299572, -1.668186, 1.808510, -1.711121, -1.570796, 2.870369], a=1.4000, v=1.0500, r=0.000000)
  popup("Program complete", "pick", blocking=False)
end
pick()
'''


@pytest.fixture(scope="module")
def ge():
    spec = importlib.util.spec_from_file_location("gripper_export", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_steps_come_after_the_arm_reaches_their_points(ge):
    lines = ge.add_steps(PROGRAM, [(0, 0.0), (1, 1.0)], 3).splitlines()
    moves = [i for i, line in enumerate(lines) if line.startswith("  movel(")]
    assert lines[moves[0] + 2].startswith('  gripper_move("SET POS 0 ')
    assert lines[moves[1] + 2].startswith('  gripper_move("SET POS 255 ')
    # The arm comes to rest where the gripper moves, and still blends elsewhere.
    assert [re.search(r"r=([0-9.]+)\)", lines[i])[1] for i in moves] == ["0", "0", "0.001000"]


def test_the_gripper_is_checked_before_the_arm_moves(ge):
    text = ge.add_steps(PROGRAM, [(1, 1.0)], 3)
    body = text.index("\n  gripper_start()\n")
    assert body < text.index("popup(\"Press OK") < text.index("movej(")
    assert f'socket_open("127.0.0.1", {URCAP_PORT}, "gripper")' in text


def test_nothing_else_in_the_program_changes(ge):
    text = ge.add_steps(PROGRAM, [(1, 0.5)], 3)
    kept = [line for line in text.splitlines() if line in PROGRAM.splitlines()]
    assert len(kept) == len(PROGRAM.splitlines()) - 1  # all but the move that lost its blend


def test_the_same_settings_as_the_bridge_and_no_more(ge):
    """Speed and force reach the gripper as the bridge would send them, under the same caps."""
    with (ROOT / "config" / "arm-a.example.toml").open("rb") as f:
        config = parse_config(tomllib.load(f)).gripper
    assert (ge.SPEED_CM_S[1], ge.FORCE_N[1]) == (config.max_speed * 100, config.max_force)
    model = MODELS["2F-140"]
    for speed, force in ((3, 10), (6.5, 25), (10, 40), (99, 999), (0, 0)):
        want = GripperMove(0.4, min(max(speed / 100, 0.03), config.max_speed), min(max(force, 10), config.max_force))
        pos, spe, grip = to_registers(model, want)
        assert f'"SET POS {pos} SPE {spe} FOR {grip} GTO 1", {pos})' in ge.add_steps(PROGRAM, [(0, 0.4)], 3, speed, force)


def test_marks_become_steps(ge):
    none = ge.NO_STEP
    assert ge.steps_from([0.0, none, 1.0, 1.0, none, 0.4]) == [(0, 0.0), (2, 1.0), (5, 0.4)]
    # Blender's Subdivide puts a point halfway between a marked and an unmarked one.
    assert ge.steps_from([none, (none + 1.0) / 2, 1.0]) == [(2, 1.0)]
    assert ge.steps_from([float("nan"), none]) == []
    with pytest.raises(ge.ExportProblem, match="Point 2"):
        ge.steps_from([0.0, 1.5])


@pytest.mark.parametrize("program, steps, points, why", [
    (PROGRAM, [], 3, "No gripper steps"),
    (PROGRAM, [(0, 1.0)], 4, "4 points but the program has 3 moves"),
    ("", [(0, 1.0)], 3, "does not start as expected"),
    (PROGRAM.replace(", r=0.001000", ""), [(1, 1.0)], 3, "Could not read the move to point 2"),
])
def test_a_program_it_cannot_read_is_refused(ge, program, steps, points, why):
    with pytest.raises(ge.ExportProblem, match=why):
        ge.add_steps(program, steps, points)


def test_the_urp_holds_the_new_program(ge):
    urp = ("<URProgram><Script type=\"File\"><cachedContents>old &lt; text</cachedContents>"
           "<file>old.script</file></Script></URProgram>")
    script = ge.add_steps(PROGRAM, [(1, 1.0)], 3)
    doc = xml.dom.minidom.parseString(ge.add_to_urp(urp, script, "pick.script"))
    assert doc.getElementsByTagName("cachedContents")[0].firstChild.data == script
    assert doc.getElementsByTagName("file")[0].firstChild.data == "pick.script"
    with pytest.raises(ge.ExportProblem):
        ge.add_to_urp("<URProgram/>", script, "pick.script")


def test_the_download_has_all_that_setup_needs(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "OUT", tmp_path / "downloads")
    build_site.build()
    with zipfile.ZipFile(tmp_path / "downloads" / "ur10e-station-twin.zip") as z:
        names = {n.removeprefix("ur10e-station-twin/") for n in z.namelist()}
        manifest = tomllib.loads(z.read("ur10e-station-twin/station_gripper/blender_manifest.toml").decode())
        assert b"\r\n" in z.read("ur10e-station-twin/setup.cmd")
        assert b"\r" not in z.read("ur10e-station-twin/setup.sh")
    assert {"setup.sh", "setup.cmd", "setup_station.py", "ur10e_station_twin.blend", "station_gripper/__init__.py",
            "station_gripper/gripper_live.py", "station_gripper/gripper_export.py"} <= names
    assert manifest["id"] == "ur_station_gripper"
    setup = (ROOT / "twin" / "setup_station.py").read_text(encoding="utf-8")
    assert re.search(r'^SHA256 = "[0-9a-f]{64}"$', setup, re.M)
