"""Command-line entry point.

    ur-robot-bridge --config config/arm-a.toml --fake

The status window (Milestone 4) and the UR driver (Milestone 3) are not built
yet, so for now the bridge runs without a window against the fake driver.
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import signal
import sys

from . import __version__
from .bridge import Bridge
from .config import ConfigError, load_config
from .driver.fake import FakeDriver
from .limits import MotionRefused
from .servers import PortInUse, Servers

log = logging.getLogger("ur_robot_bridge")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ur-robot-bridge", description="Drive a Universal Robots e-Series arm from OSC and WebSocket messages.")
    parser.add_argument("--config", required=True, help="path to the arm's TOML config file")
    parser.add_argument("--fake", action="store_true", help="use the in-memory fake robot")
    parser.add_argument("--verbose", action="store_true", help="log more detail")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )

    try:
        config = load_config(args.config)
    except ConfigError as e:
        print(f"Config error: {e}", file=sys.stderr)
        return 2
    for w in config.warnings:
        log.warning(w)

    if not args.fake:
        print("The UR driver is not built yet (Milestone 3). Run with --fake.", file=sys.stderr)
        return 2

    driver = FakeDriver(pose=_middle_pose(config), tcp_offset=config.tool.tcp_offset)
    bridge = Bridge(config, driver)
    try:
        bridge.start()
    except MotionRefused as e:
        print(f"Cannot start: {e}", file=sys.stderr)
        bridge.shutdown()
        return 1

    try:
        asyncio.run(_serve(bridge, config))
    except PortInUse as e:
        print(e.strerror, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    finally:
        bridge.shutdown()
        log.info("Stopped")
    return 0


async def _serve(bridge: Bridge, config) -> None:
    servers = Servers(bridge, config)
    await servers.start()
    p = config.ports
    log.info("Driving %s (fake driver)", config.robot.name)
    log.info("OSC in on %s:%d, OSC out to %s:%d", config.network.bind, p.osc_in, config.network.bind, p.osc_out)
    log.info("WebSocket at ws://localhost:%d/ws, status at http://localhost:%d/status", p.http, p.http)
    log.info("Press Ctrl+C to stop")

    done = asyncio.Event()
    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, done.set)
        except (NotImplementedError, RuntimeError):
            pass  # Windows: Ctrl+C arrives as KeyboardInterrupt
    try:
        await done.wait()
    finally:
        bridge.stop("Bridge shutting down")
        await servers.stop()


def _middle_pose(config):
    lo, hi = config.limits.box_min, config.limits.box_max
    return (*((a + b) / 2 for a, b in zip(lo, hi)), *config.tool.orientation)


if __name__ == "__main__":
    sys.exit(main())
