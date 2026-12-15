from pathlib import Path

import pytest

from ur_robot_bridge.config import ConfigError, load_config, parse_config

from .conftest import EXAMPLE, example_data, make_config


def test_example_config_loads_without_warnings():
    cfg = load_config(EXAMPLE)
    assert cfg.robot.target == "sim"
    assert cfg.robot.address == "127.0.0.1"
    assert cfg.limits.box_min == (-0.4, -0.9, 0.15)
    assert cfg.limits.watchdog_s == 0.25
    assert cfg.servo.dt == pytest.approx(1 / 250)
    assert cfg.warnings == ()


def test_missing_file(tmp_path):
    with pytest.raises(ConfigError, match="not found"):
        load_config(tmp_path / "nope.toml")


def test_invalid_toml(tmp_path):
    p = tmp_path / "bad.toml"
    p.write_text("[robot\n")
    with pytest.raises(ConfigError, match="not valid TOML"):
        load_config(p)


def test_box_is_required():
    data = example_data()
    del data["limits"]["box_min"]
    with pytest.raises(ConfigError, match="box_min"):
        parse_config(data)


def test_unknown_setting_is_an_error():
    with pytest.raises(ConfigError, match="max_sped"):
        make_config(limits={"max_sped": 0.1})


def test_box_min_must_be_below_box_max():
    with pytest.raises(ConfigError, match="box_min.y"):
        make_config(limits={"box_min": [-0.4, -0.3, 0.15]})


def test_box_floor_must_be_above_table():
    with pytest.raises(ConfigError, match="table_z"):
        make_config(limits={"box_min": [-0.4, -0.9, 0.05]})


def test_box_floor_close_to_table_warns():
    cfg = make_config(limits={"box_min": [-0.4, -0.9, 0.08]})
    assert any("table" in w for w in cfg.warnings)


def test_looser_limits_load_with_warnings():
    cfg = make_config(limits={"max_speed": 0.5, "watchdog_ms": 1000})
    assert len(cfg.warnings) == 2
    assert any("max_speed" in w for w in cfg.warnings)


def test_tighter_limits_load_without_warnings():
    cfg = make_config(limits={"max_speed": 0.1, "max_step": 0.02, "approach_speed": 0.02})
    assert cfg.warnings == ()


def test_approach_speed_cannot_exceed_max_speed():
    with pytest.raises(ConfigError, match="approach_speed"):
        make_config(limits={"max_speed": 0.04})


@pytest.mark.parametrize("key", ["max_speed", "max_accel", "max_step", "watchdog_ms"])
def test_limits_must_be_positive(key):
    with pytest.raises(ConfigError, match=key):
        make_config(limits={key: 0})


def test_robot_target_needs_host():
    with pytest.raises(ConfigError, match="host is empty"):
        make_config(robot={"target": "robot"})


def test_robot_target_value():
    with pytest.raises(ConfigError, match="target"):
        make_config(robot={"target": "arm"})


def test_bind_must_be_localhost():
    with pytest.raises(ConfigError, match="bind"):
        make_config(network={"bind": "0.0.0.0"})


def test_servo_ranges():
    with pytest.raises(ConfigError, match="lookahead"):
        make_config(servo={"lookahead": 0.5})
    with pytest.raises(ConfigError, match="gain"):
        make_config(servo={"gain": 50})
    with pytest.raises(ConfigError, match="rate_hz"):
        make_config(servo={"rate_hz": 1000})


def test_ports_must_differ():
    with pytest.raises(ConfigError, match="different"):
        make_config(ports={"osc_out": 9000})


def test_tcp_offset_in_millimetres_is_caught():
    with pytest.raises(ConfigError, match="metres"):
        make_config(tool={"tcp_offset": [0, 0, 194, 0, 0, 0]})


def test_orientation_in_degrees_is_caught():
    with pytest.raises(ConfigError, match="radians"):
        make_config(tool={"orientation": [180, 0, 0]})


def test_vectors_need_the_right_length():
    with pytest.raises(ConfigError, match="tcp_offset"):
        make_config(tool={"tcp_offset": [0, 0, 0.194]})
    with pytest.raises(ConfigError, match="box_max"):
        make_config(limits={"box_max": [0.4, -0.4]})


def test_booleans_are_not_numbers():
    with pytest.raises(ConfigError, match="max_speed"):
        make_config(limits={"max_speed": True})


def test_allowed_origins():
    cfg = make_config(network={"allowed_origins": ["https://me.github.io"]})
    assert cfg.network.allowed_origins == ("https://me.github.io",)
    for bad in (["me.github.io"], ["https://me.github.io/"], ["https://me.github.io/page"], "https://x.org"):
        with pytest.raises(ConfigError, match="allowed_origins"):
            make_config(network={"allowed_origins": bad})


def test_clips_folder_is_taken_from_the_config_files_folder(tmp_path):
    text = EXAMPLE.read_text().replace('# folder = "clips"', 'folder = "my-clips"')
    p = tmp_path / "arm.toml"
    p.write_text(text)
    assert load_config(p).clips.folder == tmp_path / "my-clips"


def test_clips_folder_defaults_to_documents_per_arm():
    cfg = load_config(EXAMPLE)
    assert cfg.clips.folder == Path("~/Documents/ur-robot-bridge/clips/arm-a").expanduser()
    assert cfg.clips.max_seconds == 60


def test_clips_cannot_be_longer_than_a_minute():
    data = example_data()
    data["clips"] = {"max_seconds": 120}
    with pytest.raises(ConfigError, match="max_seconds"):
        parse_config(data)


def test_looser_joint_caps_are_warned_about():
    data = example_data()
    data["limits"]["max_joint_speed"] = 1.0
    assert any("max_joint_speed" in w for w in parse_config(data).warnings)
