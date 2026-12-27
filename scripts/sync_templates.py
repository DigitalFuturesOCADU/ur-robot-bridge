"""Copy templates/_shared/bridge.md into every template's AGENTS.md, and into the skill.

    uv run python scripts/sync_templates.py          # update the copies
    uv run python scripts/sync_templates.py --check  # exit 1 if any copy is out of date

Each template folder is copied whole by students, and the skill in
skills/ur-robot-bridge is installed on its own, so each carries its own copy of
the shared text between the two markers below. Edit the shared file, then
run this. tests/test_templates.py runs the check.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"
SHARED = TEMPLATES / "_shared" / "bridge.md"
SKILL_GUIDE = ROOT / "skills" / "ur-robot-bridge" / "references" / "messages.md"
START = "<!-- bridge:start (copied from templates/_shared/bridge.md by scripts/sync_templates.py, edit it there) -->"
END = "<!-- bridge:end -->"


def template_dirs() -> list[Path]:
    return sorted(p for p in TEMPLATES.iterdir() if p.is_dir() and not p.name.startswith("_"))


def copies() -> list[Path]:
    """Every file that carries the shared text."""
    return [folder / "AGENTS.md" for folder in template_dirs()] + [SKILL_GUIDE]


def synced(text: str, shared: str) -> str:
    """The file's text with the shared block replaced."""
    if START not in text or END not in text:
        raise ValueError("missing the bridge:start and bridge:end markers")
    head, rest = text.split(START, 1)
    _, tail = rest.split(END, 1)
    return f"{head}{START}\n\n{shared.strip()}\n\n{END}{tail}"


def main() -> int:
    check = "--check" in sys.argv
    shared = SHARED.read_text(encoding="utf-8")
    stale = []
    for path in copies():
        text = path.read_text(encoding="utf-8")
        new = synced(text, shared)
        if new != text:
            stale.append(path.relative_to(ROOT))
            if not check:
                path.write_text(new, encoding="utf-8")
    if check and stale:
        print("Out of date, run scripts/sync_templates.py:", *stale, sep="\n  ")
        return 1
    print(("Updated: " + ", ".join(map(str, stale))) if stale else "All copies up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
