from __future__ import annotations

import copy
import tempfile
import tomllib
from pathlib import Path

import pytest

from ur_robot_bridge.config import Config, parse_config
from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.limits import MotionGate

EXAMPLE = Path(__file__).resolve().parent.parent / "config" / "arm-a.example.toml"


def example_data() -> dict:
    with EXAMPLE.open("rb") as f:
        return tomllib.load(f)


def make_config(**sections) -> Config:
    """The example config with some values replaced, e.g. limits={"max_step": 0.02}."""
    data = copy.deepcopy(example_data())
    # Tests never touch the real clips folder in ~/Documents.
    data["clips"] = {"folder": tempfile.mkdtemp(prefix="clips-")}
    for section, values in sections.items():
        data.setdefault(section, {}).update(values)
    return parse_config(data)


@pytest.fixture
def config() -> Config:
    return make_config()


@pytest.fixture
def driver() -> FakeDriver:
    # Start near the middle of the example box, tool pointing down.
    return FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))


@pytest.fixture
def gate(driver: FakeDriver, config: Config) -> MotionGate:
    g = MotionGate(driver, config)
    g.connect()
    return g
