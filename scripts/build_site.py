"""Make the site's downloads: the URSim kit, the station twin, the agent skill,
and each example and starter, zipped.

    uv run python scripts/build_site.py

The zips go in site/downloads, which git ignores. The site is then site/ as it
stands, ready to open from disk or to serve:

    uv run python -m http.server -d site 8000

The GitHub Pages workflow runs this, then publishes site/.
"""

from __future__ import annotations

import shutil
import sys
import zipfile
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
OUT = REPO / "site" / "downloads"
SKIP_NAMES = {".DS_Store", "__pycache__", ".gitattributes", "Thumbs.db"}
EXECUTABLE = {".sh"}
STAMP = (2026, 1, 1, 0, 0, 0)  # every entry gets this date, so a rebuild makes the same bytes


def files_in(folder: Path) -> list[Path]:
    found = []
    for path in sorted(folder.rglob("*")):
        rel = path.relative_to(folder)
        if any(part in SKIP_NAMES or part.endswith(".pyc") for part in rel.parts):
            continue
        if path.is_file():
            found.append(path)
    return found


def make_zip(name: str, parts: list[tuple[Path, str]]) -> Path:
    """Zip each (folder, name inside the zip) into OUT/name."""
    target = OUT / name
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED) as z:
        for folder, inside in parts:
            files = files_in(folder)
            if not files:
                sys.exit(f"Nothing to zip in {folder}")
            for path in files:
                info = zipfile.ZipInfo(f"{inside}/{path.relative_to(folder).as_posix()}", STAMP)
                mode = 0o755 if path.suffix in EXECUTABLE else 0o644
                info.external_attr = (0o100000 | mode) << 16
                info.compress_type = zipfile.ZIP_DEFLATED
                z.writestr(info, path.read_bytes())
    return target


def build() -> list[Path]:
    if OUT.exists():
        shutil.rmtree(OUT)
    OUT.mkdir(parents=True)
    made = [make_zip("ursim-kit.zip", [(REPO / "tools" / "ursim-kit", "ursim-kit")])]
    made.append(make_zip("ur10e-station-twin.zip", [(REPO / "twin", "ur10e-station-twin")]))

    made.append(make_zip("ur-robot-bridge-skill.zip", [(REPO / "skills" / "ur-robot-bridge", "ur-robot-bridge")]))

    examples = REPO / "examples"
    made.append(make_zip("examples.zip", [(examples, "ur-bridge-examples")]))
    for tool in sorted(p for p in examples.iterdir() if p.is_dir()):
        made.append(make_zip(f"examples-{tool.name}.zip", [(tool, f"{tool.name}-examples")]))

    for tool in sorted(p for p in (REPO / "templates").iterdir() if p.is_dir() and not p.name.startswith("_")):
        made.append(make_zip(f"starter-{tool.name}.zip", [(tool, f"{tool.name}-starter")]))
    return made


def main() -> None:
    for path in build():
        print(f"{path.relative_to(REPO)}  {path.stat().st_size // 1024} KB")


if __name__ == "__main__":
    main()
