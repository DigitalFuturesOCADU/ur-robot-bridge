"""Startup rules and the command line, with the fake driver."""

import asyncio
import socket
import subprocess
import sys
import time
from pathlib import Path

import pytest

from ur_robot_bridge import instance
from ur_robot_bridge.app import StartupError, _check_single_instance

from .conftest import EXAMPLE
from .test_servers import Running, free_port, make_config_with_free_ports


def test_a_second_bridge_refuses_to_start():
    async def go():
        async with Running() as r:
            with pytest.raises(StartupError, match="Another bridge is already running, for arm-a"):
                await asyncio.to_thread(_check_single_instance, r.config)

    asyncio.run(go())


def test_a_port_held_by_another_program_is_named():
    config = make_config_with_free_ports()
    with socket.socket() as s:
        s.bind(("127.0.0.1", config.ports.http))
        s.listen()
        with pytest.raises(StartupError, match=f"Port {config.ports.http} .* another program"):
            _check_single_instance(config)


def _write_config(tmp_path: Path) -> tuple[Path, int]:
    http = free_port()
    text = EXAMPLE.read_text()
    text = text.replace("osc_in = 9000", f"osc_in = {free_port(socket.SOCK_DGRAM)}")
    text = text.replace("osc_out = 9001", f"osc_out = {free_port(socket.SOCK_DGRAM)}")
    text = text.replace("http = 8765", f"http = {http}")
    assert f"http = {http}" in text
    path = tmp_path / "arm.toml"
    path.write_text(text)
    return path, http


def test_headless_bridge_runs_and_stops_from_the_command_line(tmp_path):
    config, port = _write_config(tmp_path)
    cli = [sys.executable, "-m", "ur_robot_bridge"]
    proc = subprocess.Popen([*cli, "--config", str(config), "--fake", "--no-window"], stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)
    try:
        deadline = time.monotonic() + 15
        while instance.running_status(port) is None:
            assert proc.poll() is None, proc.stdout.read()
            assert time.monotonic() < deadline, "bridge did not start"
            time.sleep(0.2)

        status = subprocess.run([*cli, "--status", "--config", str(config)], capture_output=True, text=True, timeout=10)
        assert status.returncode == 0
        assert "Bridge running for arm-a (fake robot)" in status.stdout

        second = subprocess.run([*cli, "--config", str(config), "--fake", "--no-window"], capture_output=True, text=True, timeout=10)
        assert second.returncode == 1
        assert "Another bridge is already running" in second.stderr

        stop = subprocess.run([*cli, "--stop", "--config", str(config)], capture_output=True, text=True, timeout=20)
        assert stop.returncode == 0, stop.stderr
        assert proc.wait(timeout=10) == 0
        log = proc.stdout.read()
        assert "Shutdown requested" in log and "Stopped" in log
    finally:
        if proc.poll() is None:
            proc.kill()

    after = subprocess.run([*cli, "--status", "--config", str(config)], capture_output=True, text=True, timeout=10)
    assert after.returncode == 1
    assert "No bridge is running" in after.stdout
