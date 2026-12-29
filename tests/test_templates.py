"""The student templates and the skill carry the shared agent guide, and it matches the bridge."""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_templates  # noqa: E402

from ur_robot_bridge.room import ASK, DRIVES, GIVE, STOP  # noqa: E402
from ur_robot_bridge.messages import Message, MessageError, parse_command  # noqa: E402

TEMPLATES = sync_templates.template_dirs()


def test_there_are_templates():
    assert TEMPLATES


@pytest.mark.parametrize("folder", TEMPLATES, ids=lambda p: p.name)
def test_each_template_has_agent_files_and_a_readme(folder):
    assert (folder / "AGENTS.md").is_file()
    assert (folder / "README.md").is_file()
    assert "@AGENTS.md" in (folder / "CLAUDE.md").read_text()


@pytest.mark.parametrize("path, text", sync_templates.wanted().items(), ids=lambda v: v.parent.name if isinstance(v, Path) else "")
def test_each_copy_of_a_shared_file_is_current(path, text):
    assert path.is_file() and path.read_text(encoding="utf-8") == text, "run scripts/sync_templates.py"


def test_every_address_in_the_guide_is_one_the_bridge_reads():
    shared = (sync_templates.TEMPLATES / "_shared" / "bridge.md").read_text(encoding="utf-8")
    send_table = shared.split("| Send |", 1)[1].split("| Receive |", 1)[0]
    addresses = set(re.findall(r"`(/[a-z/]+)`", send_table))
    assert {"/move", "/target", "/look", "/stop", "/workspace/set"} <= addresses
    for address in addresses:
        try:
            parse_command(Message(address, []))
        except MessageError as e:
            # Missing arguments are fine. An unknown address is not.
            assert not str(e).startswith("Unknown address"), f"{address}: {e}"


# Phone starters

PAGES = [*(p for d in sync_templates.phone_dirs() for p in sorted(d.glob("*.html"))), sync_templates.REMOTE / "index.html"]
SCRIPTS = [p for d in [*sync_templates.phone_dirs(), sync_templates.REMOTE] for p in sorted(d.glob("*.js")) if p.name != "phone-robot.js"]
CODE = sync_templates.ROBOT_JS.read_text(encoding="utf-8")


def test_the_phone_script_sends_only_what_the_bridge_takes_from_a_phone():
    sent = set(re.findall(r"(?:tell|drive|stream)\('(/[a-z/]+)'", CODE))
    assert sent <= DRIVES | {STOP, ASK, GIVE}
    assert {"/target", "/move", STOP, ASK, GIVE} <= sent


def test_the_phone_guide_names_what_the_script_has():
    guide = (sync_templates.TEMPLATES / "_shared" / "phones.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`((?:robot|enableRobot)[A-Za-z]*)", guide))
    has = set(re.findall(r"\b((?:robot|enableRobot)[A-Z][A-Za-z]*)\b", CODE)) - {"robotId"}
    assert named == has


@pytest.mark.parametrize("page", PAGES, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_every_phone_page_loads_the_same_library_versions(page):
    text = page.read_text(encoding="utf-8")
    libraries = dict(re.findall(r"npm/((?:p5|three)-phone)@([0-9.]+)/", text))
    everywhere = " ".join(p.read_text(encoding="utf-8") for p in PAGES)
    for name, version in libraries.items():
        assert set(re.findall(rf"npm/{name}@([0-9.]+)/", everywhere)) == {version}
    assert len(libraries) == 1
    assert text.index("-phone@") < text.index('src="phone-robot.js"')


@pytest.mark.parametrize("path", SCRIPTS, ids=lambda p: f"{p.parent.name}/{p.name}")
def test_no_phone_page_has_a_room_or_server_in_it(path):
    text = path.read_text(encoding="utf-8")
    assert not re.search(r"workers\.dev|wss?://|shareSetup|\broom\s*:|\bhost\s*:", text)
