"""Which config the bridge starts with when not given one."""

import argparse
from pathlib import Path

import pytest

from ur_robot_bridge import app, paths
from ur_robot_bridge.config import load_config


def args(config=None, fake=False):
    return argparse.Namespace(config=config, fake=fake)


@pytest.fixture
def settings(tmp_path, monkeypatch):
    folder = tmp_path / "settings"
    monkeypatch.setattr(paths, "settings_dir", lambda: folder)
    return folder


def test_a_given_config_wins(settings):
    path, fake, note = app._config_choice(args("x.toml"))
    assert path == Path("x.toml") and not fake and note is None
    assert app._config_choice(args("x.toml", fake=True))[1]


def test_the_settings_folder_config_drives_the_arm(settings):
    settings.mkdir()
    (settings / "arm.toml").write_text(paths.example_config_path().read_text())
    path, fake, note = app._config_choice(args())
    assert path == settings / "arm.toml" and not fake and note is None


def test_without_a_config_it_is_the_fake_robot_and_says_so(settings):
    path, fake, note = app._config_choice(args())
    assert path == paths.example_config_path()
    assert fake
    assert str(settings / "arm.toml") in note and "fake robot" in note
    load_config(path)  # the example loads


def test_the_settings_folder_is_per_platform(monkeypatch, tmp_path):
    monkeypatch.setattr(paths.sys, "platform", "darwin")
    assert paths.settings_dir() == Path.home() / "Library" / "Application Support" / "ur-robot-bridge"
    monkeypatch.setattr(paths.sys, "platform", "win32")
    monkeypatch.setenv("APPDATA", str(tmp_path))
    assert paths.settings_dir() == tmp_path / "ur-robot-bridge"


def test_the_example_never_points_at_a_robot():
    # Hard rule: nothing an agent ships may drive a real arm by default.
    config = load_config(paths.example_config_path())
    assert config.robot.target == "sim"
    assert config.robot.host == ""


def test_the_note_shows_in_the_window():
    from .test_bridge import make_bridge

    bridge, driver, clock = make_bridge()
    bridge.add_start_note("No arm config here")
    assert "No arm config here" in bridge.snapshot()["warnings"]
