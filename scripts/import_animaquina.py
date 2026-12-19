"""Bring the Animaquina guide into the site as site/animaquina.html.

The guide is written on its own, as 3dfiles/animaquina/guide.html, with its own
style and script and its pictures inside the file. This keeps its content and
gives it the site's header, stylesheet and script, so it reads as one page of
the site. It also copies the UR meshes' licence into twin/, which the site
build zips as a download. Run it again after the guide changes:

    uv run python scripts/import_animaquina.py [path/to/guide.html]

3dfiles/ is not in git, so this runs on a maintainer's computer. The page it
writes is in git, and the site builds without 3dfiles/.

It does not touch twin/ur10e_station_twin.blend. tools/station-twin/rig_gripper.py
writes that one, and the copies in 3dfiles/ may be older.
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
IMAGES = ["animaquina-station.jpg", "animaquina-gripper.jpg", "animaquina-gripper-tab.jpg"]  # in the guide's order
TWIN = REPO / "twin"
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


def convert(guide: str, index: str) -> tuple[str, list[bytes]]:
    body = between(guide, '<header class="hero">', "<footer>")
    credits = between(guide, "<footer>", "</footer>")[len("<footer>"):].strip()

    # The pictures are data URIs in the guide. The site serves them as files.
    data_uri = r'src="data:image/jpeg;base64,([A-Za-z0-9+/=\s]+)"'
    pictures = [base64.b64decode(p) for p in re.findall(data_uri, body)]
    if len(pictures) != len(IMAGES):
        sys.exit(f"The guide has {len(pictures)} JPEG pictures, not {len(IMAGES)}. Update IMAGES.")
    names = iter(IMAGES)
    body = re.sub(data_uri, lambda m: f'src="assets/img/{next(names)}"', body)
    body = body.replace("<figure", '<figure class="framed"')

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
    return page, pictures


def main() -> None:
    guide_path = Path(sys.argv[1]) if len(sys.argv) > 1 else GUIDE
    if not guide_path.is_file():
        sys.exit(f"No guide at {guide_path}")
    page, pictures = convert(guide_path.read_text(encoding="utf-8"), (SITE / "index.html").read_text(encoding="utf-8"))
    PAGE.write_text(page, encoding="utf-8")
    for name, picture in zip(IMAGES, pictures):
        (SITE / "assets" / "img" / name).write_bytes(picture)
    print(f"Wrote {PAGE.name} and its {len(pictures)} pictures")

    if UR_LICENCE.is_file():
        shutil.copyfile(UR_LICENCE, TWIN / UR_LICENCE.name)
        print(f"Copied {UR_LICENCE.name} into twin/")


if __name__ == "__main__":
    main()
