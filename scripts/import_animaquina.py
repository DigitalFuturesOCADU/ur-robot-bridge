"""Bring the Animaquina guide into the site as site/animaquina.html.

The guide is written on its own, as 3dfiles/animaquina/guide.html, with its own
style and script and its picture inside the file. This keeps its content and
gives it the site's header, stylesheet and script, so it reads as one page of
the site. It also copies the station file and the UR meshes' licence into
twin/, which the site build zips as a download. Run it again after the guide
or the station file changes:

    uv run python scripts/import_animaquina.py [path/to/guide.html]

3dfiles/ is not in git, so this runs on a maintainer's computer. The page it
writes is in git, and the site builds without 3dfiles/.
"""

from __future__ import annotations

import base64
import re
import shutil
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
SITE = REPO / "site"
GUIDE = REPO / "3dfiles" / "animaquina" / "guide.html"
PAGE = SITE / "animaquina.html"
IMAGE = "assets/img/animaquina-station.jpg"
TWIN = REPO / "twin"
BLEND = "ur10e_station_twin.blend"
UR_LICENCE = REPO / "3dfiles" / "ur10e_meshes" / "LICENSE-ur_description.txt"
DOWNLOAD = "downloads/ur10e-station-twin.zip"  # made by scripts/build_site.py
COURSE_FILES = "Get <code>ur10e_station_twin.blend</code> from the course files and put it in your own project folder."


def between(text: str, start: str, end: str) -> str:
    """The text from start up to end, start included, or fail naming the marker."""
    i = text.find(start)
    if i < 0:
        sys.exit(f"Cannot find {start!r} in the guide. Has its layout changed?")
    j = text.find(end, i)
    if j < 0:
        sys.exit(f"Cannot find {end!r} after {start!r} in the guide.")
    return text[i:j]


def site_header(html: str) -> str:
    """The header of index.html, with Animaquina marked as the current page."""
    header = between(html, '<header class="site-header">', "</header>") + "</header>"
    header = header.replace(' aria-current="page"', "")
    return header.replace('<a href="animaquina.html">', '<a href="animaquina.html" aria-current="page">')


def site_footer(html: str) -> str:
    return between(html, '<footer class="site-footer">', "</footer>") + "</footer>"


def convert(guide: str, index: str) -> tuple[str, bytes]:
    body = between(guide, '<header class="hero">', "<footer>")
    credits = between(guide, "<footer>", "</footer>")[len("<footer>"):].strip()

    # The picture is a data URI in the guide. The site serves it as a file.
    m = re.search(r'src="data:image/jpeg;base64,([A-Za-z0-9+/=\s]+)"', body)
    if not m:
        sys.exit("Cannot find the guide's picture, a JPEG data URI.")
    picture = base64.b64decode(m.group(1))
    body = body[: m.start()] + f'src="{IMAGE}"' + body[m.end():]
    body = body.replace("<figure>", '<figure class="framed">', 1)

    # The site's script numbers steps and adds the copy buttons and the OS
    # tabs, so the guide's own markers for those go. The site has no step
    # ticks, so the guide's line about them goes too.
    body = re.sub(r"\n\s*<p>Tick each step as you finish it\.[^<]*</p>", "", body)
    body = re.sub(r'\s*aria-selected="(true|false)"', "", body)
    body = re.sub(r'<button role="tab"(?![^>]*type=)', '<button role="tab" type="button"', body)
    body = re.sub(r' data-part="\d"', "", body)

    # The guide was written for a file handed out in class. The site offers it.
    if COURSE_FILES not in body:
        sys.exit("Cannot find where the guide says to get the station file. Update COURSE_FILES.")
    body = body.replace(COURSE_FILES, (
        f'<a href="{DOWNLOAD}">Download the station file</a>, unzip it, and put '
        "<code>ur10e_station_twin.blend</code> in your own project folder."))

    # The reference part: one h2 for the sidebar's group, its sections as h3.
    ref = body.find('<div class="part" id="reference">')
    if ref < 0:
        sys.exit("Cannot find the guide's reference part.")
    head, tail = body[:ref], body[ref:]
    tail = tail.replace('<p class="eyebrow">Reference</p>', '<p class="eyebrow">Reference</p>\n  <h2>Reference</h2>', 1)
    tail = re.sub(r'<h2 id="(\w+)"(?: style="[^"]*")?>(.*?)</h2>', r'<h3 id="\1">\2</h3>', tail)
    tail = tail.rstrip()
    if not tail.endswith("</div>"):
        sys.exit("The guide's reference part does not end where expected.")
    tail = tail[: -len("</div>")] + f'\n  <h3 id="credits">Credits</h3>\n  {credits}\n</div>'
    body = head + tail

    page = f"""<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Animaquina and the UR10e station twin</title>
<link rel="icon" href="assets/img/icon.png">
<link rel="stylesheet" href="assets/site.css">
</head>
<body data-page="animaquina">
<!-- Made from 3dfiles/animaquina/guide.html by scripts/import_animaquina.py. Edit the guide, then run it again. -->
{site_header(index)}

<div class="wrap">
<nav class="toc"></nav>
<main>
{body.strip()}
</main>
</div>

{site_footer(index)}
<script src="assets/site.js"></script>
</body>
</html>
"""
    return page, picture


def main() -> None:
    guide_path = Path(sys.argv[1]) if len(sys.argv) > 1 else GUIDE
    if not guide_path.is_file():
        sys.exit(f"No guide at {guide_path}")
    page, picture = convert(guide_path.read_text(encoding="utf-8"), (SITE / "index.html").read_text(encoding="utf-8"))
    PAGE.write_text(page, encoding="utf-8")
    (SITE / IMAGE).write_bytes(picture)
    print(f"Wrote {PAGE.relative_to(REPO)} and {IMAGE} ({len(picture) // 1024} KB)")

    blend = guide_path.parent / BLEND
    if not blend.is_file():
        sys.exit(f"No station file beside the guide, at {blend}")
    shutil.copyfile(blend, TWIN / BLEND)
    shutil.copyfile(UR_LICENCE, TWIN / UR_LICENCE.name)
    print(f"Copied {BLEND} ({blend.stat().st_size // 1024 // 1024} MB) and {UR_LICENCE.name} into twin/")


if __name__ == "__main__":
    main()
