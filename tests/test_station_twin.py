"""The station file students download: the one with moving fingers, and nothing that swaps the old one back."""
import hashlib
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))

import build_site  # noqa: E402
import import_animaquina  # noqa: E402

TWIN = ROOT / "twin" / "ur10e_station_twin.blend"
SOLID_GRIPPER = "b9b1a183ef7a07b130048ab1b5240c39c2ee977f"  # sha1 of the first file, whose fingers do not move


def sha1(data):
    return hashlib.sha1(data).hexdigest()


def test_the_download_has_the_moving_gripper(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "OUT", tmp_path / "downloads")
    build_site.build()
    with zipfile.ZipFile(tmp_path / "downloads" / "ur10e-station-twin.zip") as z:
        inside = z.read("ur10e-station-twin/ur10e_station_twin.blend")
        assert [n for n in z.namelist() if n.endswith(".blend")] == ["ur10e-station-twin/ur10e_station_twin.blend"]
    assert inside == TWIN.read_bytes()
    assert sha1(inside) != SOLID_GRIPPER


def guide(pictures):
    figures = "".join('<figure><img src="data:image/jpeg;base64,/9j/"></figure>' for _ in range(pictures))
    return (f'<header class="hero"></header>{figures}<p>{import_animaquina.COURSE_FILES}</p>'
            '<div class="part" id="reference"><p class="eyebrow">Reference</p></div>\n<footer>credits</footer>')


def test_importing_the_guide_leaves_the_station_file_alone(tmp_path, monkeypatch):
    """An older station file beside the guide must not reach the download."""
    (tmp_path / "guide.html").write_text(guide(len(import_animaquina.IMAGES)), encoding="utf-8")
    (tmp_path / "ur10e_station_twin.blend").write_bytes(b"old")
    site, twin = tmp_path / "site", tmp_path / "twin"
    (site / "assets" / "img").mkdir(parents=True)
    twin.mkdir()
    (site / "index.html").write_text((ROOT / "site" / "index.html").read_text(encoding="utf-8"), encoding="utf-8")
    (twin / "ur10e_station_twin.blend").write_bytes(b"new")
    monkeypatch.setattr(import_animaquina, "SITE", site)
    monkeypatch.setattr(import_animaquina, "PAGE", site / "animaquina.html")
    monkeypatch.setattr(import_animaquina, "TWIN", twin)
    monkeypatch.setattr(sys, "argv", ["import_animaquina.py", str(tmp_path / "guide.html")])
    import_animaquina.main()
    assert (site / "animaquina.html").is_file()
    assert (twin / "ur10e_station_twin.blend").read_bytes() == b"new"


def test_the_guide_says_what_the_gripper_shows():
    page = (ROOT / "site" / "animaquina.html").read_text(encoding="utf-8")
    for anchor in ("s-gripper", "s-gripper-keys", "s-gripper-live"):
        assert f'id="{anchor}"' in page
    assert "only been tested with the bridge's fake gripper" in page
    assert "always stay parallel" in page
    assert "about 24 mm past the tool point" in page
    assert "fingers don't move" not in page
