"""The student templates and the skill carry the shared agent guide, and it matches the bridge."""

import re
import sys
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import sync_templates  # noqa: E402

from ur_robot_bridge.messages import Message, MessageError, parse_command  # noqa: E402

TEMPLATES = sync_templates.template_dirs()


def test_there_are_templates():
    assert TEMPLATES


@pytest.mark.parametrize("folder", TEMPLATES, ids=lambda p: p.name)
def test_each_template_has_agent_files_and_a_readme(folder):
    assert (folder / "AGENTS.md").is_file()
    assert (folder / "README.md").is_file()
    assert "@AGENTS.md" in (folder / "CLAUDE.md").read_text()


@pytest.mark.parametrize("path", sync_templates.copies(), ids=lambda p: p.parent.name)
def test_each_copy_carries_the_current_shared_guide(path):
    text = path.read_text(encoding="utf-8")
    shared = sync_templates.SHARED.read_text(encoding="utf-8")
    assert sync_templates.synced(text, shared) == text, "run scripts/sync_templates.py"


def test_every_address_in_the_guide_is_one_the_bridge_reads():
    shared = sync_templates.SHARED.read_text(encoding="utf-8")
    send_table = shared.split("| Send |", 1)[1].split("| Receive |", 1)[0]
    addresses = set(re.findall(r"`(/[a-z/]+)`", send_table))
    assert {"/move", "/target", "/look", "/stop", "/workspace/set"} <= addresses
    for address in addresses:
        try:
            parse_command(Message(address, []))
        except MessageError as e:
            # Missing arguments are fine. An unknown address is not.
            assert not str(e).startswith("Unknown address"), f"{address}: {e}"
