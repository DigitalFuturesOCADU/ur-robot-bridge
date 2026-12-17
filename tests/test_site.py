"""The website in site/ and the students' URSim kit in tools/ursim-kit."""

import gzip
import importlib.util
import re
import sys
import tomllib
from html.parser import HTMLParser
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[1]
SITE = ROOT / "site"
KIT = ROOT / "tools" / "ursim-kit"
PAGES = sorted(SITE.glob("*.html"))
sys.path.insert(0, str(ROOT / "scripts"))
import build_site  # noqa: E402


class Page(HTMLParser):
    def __init__(self, text):
        super().__init__()
        self.ids, self.refs = set(), []
        self.feed(text)

    def handle_starttag(self, tag, attrs):
        a = dict(attrs)
        if "id" in a:
            self.ids.add(a["id"])
        for key in ("href", "src"):
            if a.get(key):
                self.refs.append(a[key])


PARSED = {p.name: Page(p.read_text(encoding="utf-8")) for p in PAGES}


def site_nav(text):
    return re.search(r'<header class="site-header">.*?</header>', text, re.S).group(0)


def test_the_site_has_its_pages():
    names = {p.name for p in PAGES}
    for name in ["index.html", "install.html", "simulator.html", "using.html", "messages.html",
                 "examples.html", "make.html", "how-it-works.html", "animaquina.html"]:
        assert name in names


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_every_page_has_the_same_header_and_marks_itself(page):
    text = page.read_text(encoding="utf-8")
    nav = site_nav(text)
    assert re.findall(r'<a href="([^"]+)" aria-current="page">', nav) == [page.name]
    home = site_nav((SITE / "index.html").read_text(encoding="utf-8"))
    plain = lambda s: re.sub(r'\s+', " ", s.replace(' aria-current="page"', ""))  # noqa: E731
    assert plain(nav) == plain(home)
    assert '<script src="assets/site.js"></script>' in text
    assert '<link rel="stylesheet" href="assets/site.css">' in text


def made_downloads():
    names = {"ursim-kit.zip", "ur10e-station-twin.zip", "examples.zip"}
    names |= {f"examples-{p.name}.zip" for p in (ROOT / "examples").iterdir() if p.is_dir()}
    names |= {f"starter-{p.name}.zip" for p in (ROOT / "templates").iterdir()
              if p.is_dir() and not p.name.startswith("_")}
    return names


@pytest.mark.parametrize("page", PAGES, ids=lambda p: p.name)
def test_local_links_and_anchors_resolve(page):
    for ref in PARSED[page.name].refs:
        if re.match(r"^(https?:|mailto:)", ref):
            continue
        path, _, anchor = ref.partition("#")
        if path.startswith("downloads/"):
            assert path.removeprefix("downloads/") in made_downloads(), ref
            continue
        target = page.name if not path else path
        assert (SITE / target).is_file(), f"{page.name} links to missing {ref}"
        if anchor:
            assert anchor in PARSED[target].ids, f"{page.name} links to missing anchor {ref}"


def test_every_image_is_used():
    used = " ".join(p.read_text(encoding="utf-8") for p in PAGES)
    for img in (SITE / "assets" / "img").iterdir():
        assert f"assets/img/{img.name}" in used, f"{img.name} is not on any page"


def text_files():
    for folder in (SITE, KIT):
        for path in folder.rglob("*"):
            if path.is_file() and path.suffix in {".html", ".css", ".js", ".sh", ".ps1", ".py", ".txt", ".toml"}:
                if "downloads" not in path.parts:
                    yield path


@pytest.mark.parametrize("path", list(text_files()), ids=lambda p: str(p.relative_to(ROOT)))
def test_no_em_dashes(path):
    assert "—" not in path.read_text(encoding="utf-8")


def test_the_site_never_calls_the_bridge_a_safety_system():
    for page in PAGES:
        text = page.read_text(encoding="utf-8").lower()
        assert not re.search(r"bridge (makes|keeps) (the robot|the arm|people|you) safe", text), page.name


def test_steps_have_no_ticks():
    # Chosen by the maintainer: no "I have done this step" boxes or progress bar.
    script = (SITE / "assets" / "site.js").read_text(encoding="utf-8")
    assert "localStorage.setItem('urbridge-done" not in script
    assert "done-toggle" not in script
    for page in PAGES:
        assert "Tick each step" not in page.read_text(encoding="utf-8"), page.name


# The URSim kit

def test_the_kit_config_is_the_example_set_to_ursim():
    example = (ROOT / "config" / "arm-a.example.toml").read_text(encoding="utf-8")
    kit = (KIT / "arm.toml").read_text(encoding="utf-8")
    assert kit.startswith("# Written by the URSim kit.")
    expected = example.replace('name = "arm-a"', 'name = "URSim"')
    expected = expected.replace(
        "caps.\nenabled = true", "caps.\n# Off for URSim, which has no gripper to talk to.\nenabled = false")
    assert kit.split("\n\n", 1)[1] == expected, "Copy the example's changes into tools/ursim-kit/arm.toml"
    config = tomllib.loads(kit)
    assert config["robot"]["target"] == "sim"
    assert config["robot"]["sim_host"] == "127.0.0.1"


def test_the_kit_marker_matches_its_scripts():
    marker = "# Written by the URSim kit."
    assert f'MARK="{marker}"' in (KIT / "ursim.sh").read_text()
    assert f'$Mark = "{marker}"' in (KIT / "ursim.ps1").read_text()


def test_the_kit_only_publishes_ports_to_this_computer():
    for name in ("ursim.sh", "ursim.ps1"):
        text = (KIT / name).read_text()
        assert "127.0.0.1:" in text
        assert not re.search(r'-p "?\$\{?p', text), name


def load_helper():
    spec = importlib.util.spec_from_file_location("ursim_helper", KIT / "ursim_helper.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


INSTALLATION = """<Installation><TCPSettings activePose="TCP"><availablePoses>
<tcp id="1" name="TCP" offset="0.0, 0.0, 0.0, 0.0, 0.0, 0.0"/>
<tcp id="2" name="Other" offset="0.0, 0.0, 0.5, 0.0, 0.0, 0.0"/>
</availablePoses></TCPSettings>
verified = false
</Installation>"""


def test_the_helper_sets_only_the_active_tcp(tmp_path, monkeypatch, capsys):
    helper = load_helper()
    installation = tmp_path / "default.installation"
    installation.write_bytes(gzip.compress(INSTALLATION.encode()))
    monkeypatch.setattr(helper, "INSTALLATION", installation)

    assert helper.set_tcp(str(KIT / "arm.toml"))
    text = gzip.decompress(installation.read_bytes()).decode()
    assert 'name="TCP" offset="0.0, 0.0, 0.194, 0.0, 0.0, 0.0"' in text
    assert 'name="Other" offset="0.0, 0.0, 0.5, 0.0, 0.0, 0.0"' in text
    assert "194 mm" in capsys.readouterr().out
    assert not helper.set_tcp(str(KIT / "arm.toml"))  # already set


def test_the_helper_never_confirms_safety(tmp_path, monkeypatch):
    helper = load_helper()
    installation = tmp_path / "default.installation"
    installation.write_bytes(gzip.compress(INSTALLATION.encode()))
    monkeypatch.setattr(helper, "INSTALLATION", installation)
    helper.set_tcp(str(KIT / "arm.toml"))
    assert not helper.safety_confirmed()
    assert "verified = true" not in (KIT / "ursim_helper.py").read_text().replace('"verified = true" in', "")


def test_the_station_twin_is_there_to_download():
    twin = ROOT / "twin"
    assert (twin / "ur10e_station_twin.blend").stat().st_size > 1_000_000
    assert (twin / "LICENSE-ur_description.txt").is_file()  # BSD-3 asks for the notice
    assert "downloads/ur10e-station-twin.zip" in (SITE / "animaquina.html").read_text(encoding="utf-8")
    assert "course files" not in (SITE / "animaquina.html").read_text(encoding="utf-8")


def test_the_site_build_makes_every_download(tmp_path, monkeypatch):
    monkeypatch.setattr(build_site, "OUT", tmp_path / "downloads")
    made = {p.name for p in build_site.build()}
    assert made == made_downloads()
