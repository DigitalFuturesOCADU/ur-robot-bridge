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
        make_config(limits={"box_min": [-40, -30, 15]})


def test_box_floor_must_be_above_table():
    with pytest.raises(ConfigError, match="table_z"):
        make_config(limits={"box_min": [-40, -90, 5]})


def test_box_floor_close_to_table_warns():
    cfg = make_config(limits={"box_min": [-40, -90, 8]})
    assert any("table" in w for w in cfg.warnings)


def test_looser_limits_load_with_warnings():
    cfg = make_config(limits={"max_speed": 50, "watchdog_ms": 1000})
    assert len(cfg.warnings) == 2
    assert any("max_speed" in w for w in cfg.warnings)


def test_tighter_limits_load_without_warnings():
    cfg = make_config(limits={"max_speed": 10, "max_step": 2, "approach_speed": 2})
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
    with pytest.raises(ConfigError, match="50 cm"):
        make_config(tool={"tcp_offset": [0, 0, 194, 0, 0, 0]})


def test_orientation_in_radians_is_caught():
    with pytest.raises(ConfigError, match="degrees now"):
        make_config(tool={"orientation": [3.1416, 0, 0]})


def test_a_config_still_in_metres_is_refused():
    with pytest.raises(ConfigError, match="centimetres now"):
        make_config(limits={"table_z": 0.052, "box_min": [-0.4, -0.9, 0.15], "box_max": [0.4, -0.4, 0.65]})
    with pytest.raises(ConfigError, match="centimetres now"):
        make_config(tool={"tcp_offset": [0, 0, 0.194, 0, 0, 0]})


def test_the_file_is_read_in_cm_and_degrees_and_held_in_metres_and_radians():
    import math

    cfg = make_config()
    assert cfg.limits.box_min == pytest.approx((-0.4, -0.9, 0.15))
    assert cfg.limits.table_z == pytest.approx(0.052)
    assert cfg.limits.max_speed == pytest.approx(0.25)
    assert cfg.limits.max_step == pytest.approx(0.05)
    assert cfg.limits.max_yaw == pytest.approx(math.pi / 2)
    assert cfg.tool.tcp_offset[2] == pytest.approx(0.194)
    assert cfg.tool.orientation == pytest.approx((math.pi, 0, 0))
    assert cfg.gripper.max_speed == pytest.approx(0.1)


def test_course_defaults_are_no_looser_than_before_the_switch_to_cm():
    from ur_robot_bridge.config import LimitsConfig

    d = LimitsConfig(0.05, (-0.4, -0.9, 0.15), (0.4, -0.4, 0.65))
    before = {"max_speed": 0.25, "max_accel": 0.5, "approach_speed": 0.05, "max_step": 0.05,
              "max_angular_speed": 0.3, "max_angular_accel": 1.0, "max_joint_speed": 0.5,
              "max_joint_accel": 1.0, "max_yaw": 1.5708, "max_tilt": 0.5236}
    for k, v in before.items():
        assert getattr(d, k) <= v + 1e-12, k


def test_vectors_need_the_right_length():
    with pytest.raises(ConfigError, match="tcp_offset"):
        make_config(tool={"tcp_offset": [0, 0, 19.4]})
    with pytest.raises(ConfigError, match="box_max"):
        make_config(limits={"box_max": [40, -40]})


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
    data["limits"]["max_joint_speed"] = 60.0
    assert any("max_joint_speed" in w for w in parse_config(data).warnings)


def test_the_table_is_the_course_work_surface_unless_set():
    data = example_data()
    del data["table"]
    assert parse_config(data).table == load_config(EXAMPLE).table
    assert parse_config(data).table.size == (2.44, 2.44)
    table = make_config(table={"size": [180, 90], "hole": 0}).table
    assert table.size == (1.8, 0.9) and table.hole == 0


@pytest.mark.parametrize("table", [{"size": [2.44, 2.44]}, {"size": [244]}, {"hole": -1}, {"hole": 300}, {"legs": 4}])
def test_a_table_that_cannot_be_right_is_an_error(table):
    with pytest.raises(ConfigError, match="table"):
        make_config(table=table)
