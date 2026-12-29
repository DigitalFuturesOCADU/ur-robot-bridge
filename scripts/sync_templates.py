"""Copy the shared files in templates/_shared into every place that carries them.

    uv run python scripts/sync_templates.py          # update the copies
    uv run python scripts/sync_templates.py --check  # exit 1 if any copy is out of date

- bridge.md goes into the AGENTS.md of each starter that talks to the bridge on
  the same laptop, and into the skill.
- phones.md goes into the AGENTS.md of each phone starter, and into the skill.
- phone-robot.js goes into each phone starter, and into the site's remote.

Each template folder is copied whole by students, and the skill in
skills/ur-robot-bridge is installed on its own, so each carries its own copy.
Guides go between two markers. Edit the shared file, then run this.
tests/test_templates.py runs the check.
"""

from __future__ import annotations

import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TEMPLATES = ROOT / "templates"
REFERENCES = ROOT / "skills" / "ur-robot-bridge" / "references"
ROBOT_JS = TEMPLATES / "_shared" / "phone-robot.js"
REMOTE = ROOT / "site" / "remote"


def template_dirs() -> list[Path]:
    return sorted(p for p in TEMPLATES.iterdir() if p.is_dir() and not p.name.startswith("_"))


def phone_dirs() -> list[Path]:
    return [folder for folder in template_dirs() if folder.name.startswith("phone-")]


def copies() -> dict[Path, str]:
    """Every file that carries a shared guide, and which one."""
    phones = phone_dirs()
    guides = {folder / "AGENTS.md": "phones" if folder in phones else "bridge" for folder in template_dirs()}
    return {**guides, REFERENCES / "messages.md": "bridge", REFERENCES / "phones.md": "phones"}


def synced(text: str, guide: str) -> str:
    """The file's text with the block between its markers replaced by the shared guide."""
    start = f"<!-- {guide}:start (copied from templates/_shared/{guide}.md by scripts/sync_templates.py, edit it there) -->"
    end = f"<!-- {guide}:end -->"
    if start not in text or end not in text:
        raise ValueError(f"missing the {guide}:start and {guide}:end markers")
    shared = (TEMPLATES / "_shared" / f"{guide}.md").read_text(encoding="utf-8").strip()
    head, rest = text.split(start, 1)
    return f"{head}{start}\n\n{shared}\n\n{end}{rest.split(end, 1)[1]}"


def wanted() -> dict[Path, str]:
    """What every copy should hold."""
    out = {path: synced(path.read_text(encoding="utf-8"), guide) for path, guide in copies().items()}
    script = ROBOT_JS.read_text(encoding="utf-8")
    return out | {folder / ROBOT_JS.name: script for folder in [*phone_dirs(), REMOTE]}


def main() -> int:
    check = "--check" in sys.argv
    stale = []
    for path, text in wanted().items():
        if path.is_file() and path.read_text(encoding="utf-8") == text:
            continue
        stale.append(path.relative_to(ROOT))
        if not check:
            path.write_text(text, encoding="utf-8")
    if check and stale:
        print("Out of date, run scripts/sync_templates.py:", *stale, sep="\n  ")
        return 1
    print(("Updated: " + ", ".join(map(str, stale))) if stale else "All copies up to date")
    return 0


if __name__ == "__main__":
    sys.exit(main())
