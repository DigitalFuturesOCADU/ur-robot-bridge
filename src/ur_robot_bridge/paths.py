"""Where the bridge finds its config and writes its log, when not told.

The packaged app is opened from Finder or the Start menu with no --config.
It reads the arm's config from a fixed settings folder, which an instructor
fills on each lab laptop. With no config there, it starts the fake robot
from the example config bundled with the app, so students can practise.
"""

from __future__ import annotations

import os
import sys
from importlib import resources
from pathlib import Path

APP_FOLDER = "ur-robot-bridge"
CONFIG_NAME = "arm.toml"
EXAMPLE_NAME = "example-config.toml"
LOG_NAME = "bridge.log"


def settings_dir() -> Path:
    """The per-user settings folder: Application Support on macOS, %APPDATA% on Windows."""
    if sys.platform == "darwin":
        return Path.home() / "Library" / "Application Support" / APP_FOLDER
    if sys.platform == "win32":
        base = os.environ.get("APPDATA")
        return (Path(base) if base else Path.home() / "AppData" / "Roaming") / APP_FOLDER
    base = os.environ.get("XDG_CONFIG_HOME")
    return (Path(base) if base else Path.home() / ".config") / APP_FOLDER


def user_config_path() -> Path:
    return settings_dir() / CONFIG_NAME


def example_config_path() -> Path:
    """The example config: bundled in the package when built, else the repo's."""
    bundled = Path(str(resources.files("ur_robot_bridge") / EXAMPLE_NAME))
    if bundled.is_file():
        return bundled
    return Path(__file__).resolve().parents[2] / "config" / "arm-a.example.toml"


def is_packaged() -> bool:
    """Running from a PyInstaller build."""
    return bool(getattr(sys, "frozen", False))
