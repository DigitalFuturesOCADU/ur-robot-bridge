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
                 "examples.html", "make.html", "phones.html", "how-it-works.html", "animaquina.html"]:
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
    names = {"ursim-kit.zip", "ur10e-station-twin.zip", "examples.zip", "ur-robot-bridge-skill.zip"}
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


def load_kit(name):
    spec = importlib.util.spec_from_file_location(name, KIT / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_helper():
    return load_kit("ursim_helper")


INSTALLATION = """<Installation><TCPSettings activePose="TCP"><availablePoses>
<tcp id="1" name="TCP" offset="0.0, 0.0, 0.0, 0.0, 0.0, 0.0"/>
<tcp id="2" name="Other" offset="0.0, 0.0, 0.5, 0.0, 0.0, 0.0"/>
</availablePoses></TCPSettings>
<SafetySettings>
maxTcpSpeed = 1.5
verified = false
</SafetySettings>
<PayloadSettings>
<Payload name="Payload" mass="0.0" defaultPayload="true" centerOfGravity="0.0, 0.0, 0.0" inertiaParameters="0.0, 0.0, 0.0, 0.0, 0.0, 0.0" customInertiaEnabled="false"/>
<Payload name="Vase" mass="0.4" defaultPayload="false" centerOfGravity="0.0, 0.0, 0.1" inertiaParameters="0.0, 0.0, 0.0, 0.0, 0.0, 0.0" customInertiaEnabled="false"/>
</PayloadSettings>
<ResourceControlSettings/>
</Installation>"""


def installation_at(tmp_path, monkeypatch, helper, text=INSTALLATION):
    installation = tmp_path / "default.installation"
    installation.write_bytes(gzip.compress(text.encode()))
    monkeypatch.setattr(helper, "INSTALLATION", installation)
    return lambda: gzip.decompress(installation.read_bytes()).decode()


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


def test_the_helper_sets_the_grippers_payload_from_robotiqs_manual(tmp_path, monkeypatch, capsys):
    helper = load_helper()
    read = installation_at(tmp_path, monkeypatch, helper)
    assert helper.set_payload()
    text = read()
    assert 'name="Payload" mass="1.013" defaultPayload="true" centerOfGravity="0.0, 0.0, 0.0755"' in text
    assert 'name="Vase" mass="0.4" defaultPayload="false" centerOfGravity="0.0, 0.0, 0.1"' in text
    assert "1.013 kg" in capsys.readouterr().out
    assert not helper.set_payload()  # already set
    # The numbers carry their source, so they can be checked against it.
    source = (KIT / "ursim_helper.py").read_text()
    assert "revision 2026/03/17, section 5.2.3" in source


def test_the_helper_leaves_a_payload_someone_set_alone(tmp_path, monkeypatch):
    helper = load_helper()
    mine = INSTALLATION.replace('name="Payload" mass="0.0"', 'name="Payload" mass="1.6"')
    read = installation_at(tmp_path, monkeypatch, helper, mine)
    assert not helper.set_payload()
    assert read() == mine


def test_the_helper_hands_tool_io_to_the_urcap_only_when_it_is_loaded(tmp_path, monkeypatch):
    helper = load_helper()
    read = installation_at(tmp_path, monkeypatch, helper)
    urcaps = tmp_path / "urcaps"
    urcaps.mkdir()
    monkeypatch.setattr(helper, "URCAPS", urcaps)
    assert not helper.set_tool_io()  # no URCap, so nothing to hand it to
    assert read() == INSTALLATION
    (urcaps / "Robotiq_Grippers-3.48.0.160259.jar").write_bytes(b"")
    assert helper.set_tool_io()
    assert 'ResourceId="ToolIOInterfaceControllable"' in read()
    assert 'ControllerDisplayName="Robotiq_Grippers"' in read()
    assert not helper.set_tool_io()  # already set, or set by someone on the pendant


def test_the_helper_leaves_tool_io_alone_with_no_stand_in_gripper(tmp_path, monkeypatch):
    # The developers' script shares the helper and loads the URCap by itself.
    helper = load_helper()
    read = installation_at(tmp_path, monkeypatch, helper)
    urcaps = tmp_path / "urcaps"
    urcaps.mkdir()
    (urcaps / "Robotiq_Grippers-3.48.0.160259.jar").write_bytes(b"")
    monkeypatch.setattr(helper, "URCAPS", urcaps)
    monkeypatch.setattr(helper, "STAND_IN", tmp_path / "ursim_gripper.py")
    assert not helper.set_tool_io()
    assert read() == INSTALLATION


def test_the_helper_changes_no_safety_setting(tmp_path, monkeypatch):
    helper = load_helper()
    read = installation_at(tmp_path, monkeypatch, helper)
    urcaps = tmp_path / "urcaps"
    urcaps.mkdir()
    (urcaps / "Robotiq_Grippers-3.48.0.160259.jar").write_bytes(b"")
    monkeypatch.setattr(helper, "URCAPS", urcaps)
    safety = re.search(r"<SafetySettings>.*</SafetySettings>", INSTALLATION, re.S).group(0)
    helper.set_tcp(str(KIT / "arm.toml"))
    helper.set_payload()
    helper.set_tool_io()
    assert safety in read()


def test_the_kit_holds_none_of_robotiqs_software():
    # Robotiq's licence does not allow passing the URCap on, so the kit fetches
    # it from Robotiq, and checks it is the file the kit was tested with.
    for path in KIT.rglob("*"):
        assert path.suffix not in {".jar", ".urcap", ".zip"}, path.name
    sh, ps = (KIT / "ursim.sh").read_text(), (KIT / "ursim.ps1").read_text()
    url = re.search(r'URCAP_URL="(https://[^"/]+)/', sh).group(1)
    assert url.endswith(".robotiq.com")
    assert re.search(r'\$UrcapUrl = "(https://[^"/]+)/', ps).group(1) == url
    name = re.search(r'URCAP_ZIP="([^"]+)"', sh).group(1)
    assert f'$UrcapZip = "{name}"' in ps
    digest = re.search(r'URCAP_SHA256="([0-9a-f]{64})"', sh).group(1)
    assert f'$UrcapSha256 = "{digest}"' in ps
    for text in (sh, ps):
        assert "63352" not in text  # the URCap's socket stays inside the container


# The stand-in gripper

def gripper_frame(*data):
    kit = load_kit("ursim_gripper")
    body = bytes(data)
    return body + kit.crc16(body)


def gripper_command(kit, gripper, activate, go, position, speed=255):
    """Write the three command registers, as the URCap's driver does."""
    reply = kit.answer(gripper, gripper_frame(9, 16, 0x03, 0xE8, 0, 3, 6, activate | go << 3, 0, 0, position, speed, 255))
    assert reply == gripper_frame(9, 16, 0x03, 0xE8, 0, 3)


def gripper_status(kit, gripper):
    reply = kit.answer(gripper, gripper_frame(9, 3, 0x07, 0xD0, 0, 3))
    assert reply[:3] == bytes([9, 3, 6]) and kit.crc16(reply[:-2]) == reply[-2:]
    status, _, fault, asked, position, current = reply[3:9]
    return {"activated": status >> 4 & 3 == 3, "object": status >> 6, "fault": fault, "asked": asked,
            "position": position, "current": current}


def test_the_stand_in_gripper_answers_as_a_2f_gripper_with_id_9():
    kit = load_kit("ursim_gripper")
    gripper = kit.Gripper()
    assert kit.crc16(bytes.fromhex("090301f40003")) == bytes.fromhex("448d")  # a frame the driver sends
    reply = kit.answer(gripper, bytes.fromhex("090301f40003448d"))
    assert reply[3:9] == b"GC3\x01\x07\x00"  # the 2F firmware's name, then 1.7.0
    assert kit.answer(gripper, bytes.fromhex("020301f4000345f6")) is None  # id 2: no gripper there
    assert kit.answer(gripper, bytes.fromhex("090301f400030000")) is None  # a bad checksum


def test_the_stand_in_gripper_needs_activating_then_closes_and_opens():
    kit = load_kit("ursim_gripper")
    gripper = kit.Gripper()
    gripper_command(kit, gripper, activate=0, go=1, position=255)
    gripper.step(5.0)
    assert gripper_status(kit, gripper) == {"activated": False, "object": 0, "fault": 0, "asked": 255,
                                            "position": kit.OPEN, "current": 0}
    gripper_command(kit, gripper, activate=1, go=0, position=0)
    assert not gripper_status(kit, gripper)["activated"]  # activation takes a moment
    gripper.step(kit.ACTIVATION_S + 0.1)
    assert gripper_status(kit, gripper)["activated"]

    gripper_command(kit, gripper, activate=1, go=1, position=255)
    gripper.step(0.1)
    moving = gripper_status(kit, gripper)
    assert kit.OPEN < moving["position"] < kit.CLOSED and moving["object"] == 0
    gripper.step(2.0)
    assert gripper_status(kit, gripper)["position"] == kit.CLOSED

    gripper_command(kit, gripper, activate=1, go=1, position=0, speed=0)
    gripper.step(2.0)
    assert kit.OPEN < gripper_status(kit, gripper)["position"] < kit.CLOSED  # the slowest speed takes longer
    gripper.step(4.0)
    assert gripper_status(kit, gripper)["position"] == kit.OPEN


def test_the_stand_in_gripper_never_holds_anything():
    # 1 and 2 mean the fingers stopped on an object. It has none, and its
    # description and the site say so.
    kit = load_kit("ursim_gripper")
    gripper = kit.Gripper()
    gripper_command(kit, gripper, activate=1, go=0, position=0)
    gripper.step(kit.ACTIVATION_S + 0.1)
    seen = set()
    for position in (255, 120, 0, 200):
        gripper_command(kit, gripper, activate=1, go=1, position=position)
        for _ in range(60):
            gripper.step(0.05)
            seen.add(gripper_status(kit, gripper)["object"])
    assert seen == {0, 3}
    assert "never meets an object" in (KIT / "ursim_gripper.py").read_text()
    assert "never holds anything" in (SITE / "simulator.html").read_text(encoding="utf-8")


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
