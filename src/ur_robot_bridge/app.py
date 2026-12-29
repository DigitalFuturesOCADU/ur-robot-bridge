"""Command-line entry point.

    ur-robot-bridge --config config/arm-a.toml               # URSim or the arm, from [robot] target
    ur-robot-bridge --config config/arm-a.toml --fake        # in-memory fake robot
    ur-robot-bridge --config config/arm-a.toml --no-window   # no status window, Ctrl+C to quit
    ur-robot-bridge                                          # the settings folder's arm.toml, else the fake robot
    ur-robot-bridge --fake --no-window --phones               # let phones drive the fake robot, with no window to press the button in
    ur-robot-bridge --status                                 # is a bridge running?
    ur-robot-bridge --stop                                   # stop the arm and quit a running bridge

With a window, the bridge lives as long as the window. Closing it stops the
arm, disconnects from the robot, and quits.
"""

from __future__ import annotations

import argparse
import asyncio
import html
import logging
import signal
import sys
import threading
from pathlib import Path
from typing import Callable

from . import __version__, instance, paths
from .bridge import Bridge
from .config import ConfigError, PortsConfig, load_config
from .driver.base import DriverError
from .driver.fake import FakeDriver
from .limits import MotionRefused
from .phones import PhoneSettings, Phones, page_address
from .room import NOT_ARMS, RoomError, room_server
from .servers import PortInUse, Servers

log = logging.getLogger("ur_robot_bridge")


class StartupError(Exception):
    """The bridge cannot start. The message says why and what to do."""


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="ur-robot-bridge", description="Drive a Universal Robots e-Series arm from OSC and WebSocket messages.")
    parser.add_argument("--config", help="path to the arm's TOML config file")
    parser.add_argument("--fake", action="store_true", help="use the in-memory fake robot")
    parser.add_argument("--no-window", action="store_true", help="run without the status window")
    parser.add_argument("--phones", metavar="SERVER", nargs="?", const="", help="let phones in through this server, or the config's. Without a window they are let in at once")
    parser.add_argument("--phone-page", metavar="ADDRESS", help="the page the window's code opens on a phone")
    parser.add_argument("--status", action="store_true", help="show whether a bridge is running, then exit")
    parser.add_argument("--stop", action="store_true", help="stop the arm and quit a running bridge, then exit")
    parser.add_argument("--verbose", action="store_true", help="log more detail")
    parser.add_argument("--version", action="version", version=__version__)
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
        datefmt="%H:%M:%S",
    )
    if paths.is_packaged():
        _log_to_file()

    if args.status or args.stop:
        return _remote(args)

    window = not args.no_window
    try:
        bridge, driver_name, config, phones = _prepare(args)
    except (StartupError, RoomError) as e:
        return _fail(str(e), window)
    run = _run_window if window else _run_headless
    return run(bridge, config, driver_name, phones)


# Starting


def _config_choice(args) -> tuple[Path, bool, str | None]:
    """Which config to load, whether to use the fake robot, and a note to show.

    --config wins. Without it, the settings folder's arm.toml, which an
    instructor puts on each lab laptop. Without that, the bundled example on
    the fake robot, so the app opens on a student's own laptop too.
    """
    if args.config:
        return Path(args.config), args.fake, None
    user = paths.user_config_path()
    if user.is_file():
        return user, args.fake, None
    note = (
        f"No arm config at {user}, so this is the fake robot, using the example config. "
        f"To drive an arm, an instructor puts the arm's config there as {paths.CONFIG_NAME}."
    )
    return paths.example_config_path(), True, note


def _phone_settings(args, config, fake: bool) -> PhoneSettings | None:
    """How phones can be let in, or None where they cannot. An arm never offers it."""
    asked = args.phones is not None
    if not fake and not config.robot.is_local_sim:
        if asked:
            raise RoomError(f"{NOT_ARMS}.")
        return None
    if not asked and not config.phones.enabled:
        return None
    page = config.phones.page if args.phone_page is None else args.phone_page
    return PhoneSettings(room_server(args.phones or config.phones.server), page_address(page), asked and args.no_window)


def _prepare(args) -> tuple[Bridge, str, object, PhoneSettings | None]:
    """Load the config, check no other bridge runs, and connect to the robot."""
    config_path, fake, note = _config_choice(args)
    log.info("Config: %s", config_path)
    try:
        config = load_config(config_path)
    except ConfigError as e:
        raise StartupError(f"Config error: {e}") from None
    phones = _phone_settings(args, config, fake)  # before connecting to anything
    for w in config.warnings:
        log.warning(w)

    _check_single_instance(config)

    if fake:
        driver = FakeDriver(pose=_middle_pose(config), tcp_offset=config.tool.tcp_offset)
        driver_name = "fake driver"
    else:
        address = config.robot.address
        if not address:
            raise StartupError(f"No address for target '{config.robot.target}' in [robot]. Set it or run with --fake.")
        from .driver.ur import URDriver, watchdog_period

        driver = URDriver(address, watchdog_s=watchdog_period(config.limits.max_speed, config.limits.max_accel))
        driver_name = f"{'URSim' if config.robot.target == 'sim' else 'robot'} at {address}"

    gripper = None
    if config.gripper.enabled:
        from .gripper import MODELS, FakeGripper, RobotiqGripper

        model = MODELS[config.gripper.model]
        gripper = FakeGripper(model) if fake else RobotiqGripper(config.robot.address, model)
    bridge = Bridge(config, driver, gripper=gripper)
    if note:
        log.info("%s", note)
        bridge.add_start_note(note)
    try:
        bridge.start()
    except (MotionRefused, DriverError) as e:
        bridge.shutdown()
        raise StartupError(f"Cannot start: {e}") from None
    return bridge, driver_name, config, phones


def _check_single_instance(config) -> None:
    """One bridge per laptop. Checked before connecting, so a second bridge
    never takes the robot's control connection from the first."""
    p, bind = config.ports, config.network.bind
    running = instance.running_status(p.http)
    if running is not None:
        name = running["robot"]["name"]
        raise StartupError(
            f"Another bridge is already running, for {name}. Only one bridge can run on a laptop. "
            "Close its window, or run `ur-robot-bridge --stop`."
        )
    busy = []
    if instance.port_in_use_tcp(bind, p.http):
        busy.append(f"{p.http} (HTTP and WebSocket)")
    if instance.port_in_use_udp(bind, p.osc_in):
        busy.append(f"{p.osc_in} (OSC in)")
    if busy:
        raise StartupError(
            f"Port {' and '.join(busy)} is used by another program. Close it, or change [ports] in the config."
        )


def _log_to_file() -> None:
    """The packaged app has no terminal, so it also logs to the settings folder."""
    from logging.handlers import RotatingFileHandler

    folder = paths.settings_dir()
    try:
        folder.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(folder / paths.LOG_NAME, maxBytes=1_000_000, backupCount=2, encoding="utf-8")
    except OSError as e:
        log.warning("Cannot write a log in %s: %s", folder, e)
        return
    handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
    logging.getLogger().addHandler(handler)


def _fail(message: str, window: bool) -> int:
    print(message, file=sys.stderr)
    if window:
        _show_message("ur-robot-bridge cannot start", message)
    return 1


# Running without a window


def _run_headless(bridge: Bridge, config, driver_name: str, phones: PhoneSettings | None = None) -> int:
    try:
        asyncio.run(_serve(bridge, config, driver_name, handle_signals=True, phones=phones))
    except PortInUse as e:
        print(e.strerror, file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        pass
    finally:
        _shutdown(bridge)
    return 0


async def _serve(
    bridge: Bridge,
    config,
    driver_name: str,
    *,
    handle_signals: bool,
    phones: PhoneSettings | None = None,
    on_exit: Callable[[], None] | None = None,
    ready: Callable[[asyncio.AbstractEventLoop, asyncio.Event, Servers], None] | None = None,
) -> None:
    done = asyncio.Event()
    servers = Servers(bridge, config, on_exit=on_exit or done.set, phones=phones)
    await servers.start()
    p = config.ports
    log.info("Driving %s (%s)", config.robot.name, driver_name)
    log.info("OSC in on %s:%d, OSC out to %s:%d", config.network.bind, p.osc_in, config.network.bind, p.osc_out)
    log.info("WebSocket at ws://localhost:%d/ws, status window at http://localhost:%d/", p.http, p.http)

    loop = asyncio.get_running_loop()
    if handle_signals:
        log.info("Press Ctrl+C to stop")
        if phones is not None and phones.open_at_start:
            await servers.phones.open()
        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, done.set)
            except (NotImplementedError, RuntimeError):
                pass  # Windows: Ctrl+C arrives as KeyboardInterrupt
    if ready is not None:
        ready(loop, done, servers)
    try:
        await done.wait()
    finally:
        bridge.stop("Bridge shutting down")
        await servers.stop()


def _shutdown(bridge: Bridge) -> None:
    """Stop motion and disconnect. A second Ctrl+C must not cut this short."""
    on_main = threading.current_thread() is threading.main_thread()
    previous = signal.getsignal(signal.SIGINT) if on_main else None
    if on_main:
        signal.signal(signal.SIGINT, lambda *_: log.info("Already stopping"))
    try:
        bridge.shutdown()
        log.info("Stopped")
    finally:
        if on_main:
            signal.signal(signal.SIGINT, previous)


# Running with a window


class _ServerThread(threading.Thread):
    """Runs the servers on their own event loop, so the window can own the main thread."""

    def __init__(self, bridge: Bridge, config, driver_name: str, on_exit: Callable[[], None], phones: PhoneSettings | None = None) -> None:
        super().__init__(name="servers", daemon=True)
        self._args = (bridge, config, driver_name)
        self._on_exit = on_exit
        self._phones = phones
        self._loop: asyncio.AbstractEventLoop | None = None
        self._done: asyncio.Event | None = None
        self.phones: Phones | None = None
        self.started = threading.Event()
        self.error: BaseException | None = None

    def run(self) -> None:
        def ready(loop, done, servers):
            self._loop, self._done, self.phones = loop, done, servers.phones
            self.started.set()

        try:
            asyncio.run(_serve(*self._args, handle_signals=False, on_exit=self._on_exit, ready=ready, phones=self._phones))
        except BaseException as e:  # reported to the main thread
            self.error = e
        finally:
            self.started.set()

    def stop(self) -> None:
        if self._loop is not None and self._done is not None and self.is_alive():
            self._loop.call_soon_threadsafe(self._done.set)
        self.join(timeout=10)


def _run_window(bridge: Bridge, config, driver_name: str, phones: PhoneSettings | None = None) -> int:
    import webview

    holder: dict[str, object] = {}
    done_lock = threading.Lock()
    done: list[bool] = []

    def shutdown_once(reason: str) -> None:
        """Stop the arm, then the servers, then disconnect. Safe to call twice."""
        bridge.stop(reason)  # stopping wins, even while another shutdown runs
        with done_lock:
            if done:
                return
            done.append(True)
            servers.stop()
            _shutdown(bridge)

    def close_window(reason: str = "Bridge shutting down") -> None:
        """Shut down, then close the window. Callable from any thread."""

        def run():
            shutdown_once(reason)
            w = holder.get("window")
            if w is not None:
                w.destroy()

        bridge.stop(reason)
        threading.Thread(target=run, name="close-window", daemon=True).start()

    servers = _ServerThread(bridge, config, driver_name, on_exit=close_window, phones=phones)
    servers.start()
    servers.started.wait(timeout=15)
    if servers.error is not None or not servers.is_alive():
        _shutdown(bridge)
        message = servers.error.strerror if isinstance(servers.error, PortInUse) else f"The servers did not start: {servers.error}"
        return _fail(message, window=True)

    title = f"ur-robot-bridge: {config.robot.name} ({driver_name})"
    from .window_api import WindowApi

    win = webview.create_window(
        title,
        f"http://127.0.0.1:{config.ports.http}/",
        js_api=WindowApi(bridge, servers.phones),  # Resume lives here, not on HTTP
        width=980,
        height=860,
        min_size=(520, 600),
    )
    holder["window"] = win

    def on_closing():
        # The close button and Quit both come here before the window goes.
        # Quit then ends the process at once, so shut down fully first.
        shutdown_once("Window closed")
        return True

    win.events.closing += on_closing
    _route_ctrl_c(lambda: close_window("Ctrl+C"))
    log.info("Close the window, or press Ctrl+C, to stop")
    try:
        webview.start()
    finally:
        shutdown_once("Window closed")
    return 0


def _route_ctrl_c(handler: Callable[[], None]) -> None:
    """Make Ctrl+C in the terminal call handler while a window is open.

    On macOS, pywebview hands Ctrl+C to PyObjC, which ends the process without
    running any cleanup. Replace that with our handler.
    """
    signal.signal(signal.SIGINT, lambda *_: handler())
    if sys.platform == "darwin":
        try:
            from PyObjCTools import AppHelper
        except ImportError:
            return
        AppHelper.machInterrupt = lambda signum: handler()


def _show_message(title: str, message: str) -> None:
    """A small window with an error, for when there is no terminal to read."""
    try:
        import webview
    except ImportError:
        return
    body = (
        "<!doctype html><meta charset='utf-8'>"
        "<body style='font-family:system-ui,sans-serif;padding:24px;line-height:1.5'>"
        f"<h2 style='margin-top:0'>{html.escape(title)}</h2><p>{html.escape(message)}</p></body>"
    )
    win = webview.create_window(title, html=body, width=560, height=300)
    _route_ctrl_c(win.destroy)
    webview.start()


# --status and --stop


def _remote(args) -> int:
    port = PortsConfig().http
    if args.config:
        try:
            port = load_config(args.config).ports.http
        except ConfigError as e:
            print(f"Config error: {e}", file=sys.stderr)
            return 2
    status = instance.running_status(port)
    if status is None:
        print(f"No bridge is running on port {port}.")
        return 1
    if args.status:
        print(instance.describe(status))
        return 0
    print(f"Stopping the bridge for {status['robot']['name']}...")
    if instance.request_shutdown(port):
        print("The arm is stopped and the bridge is closing.")
        return 0
    print("The bridge did not quit. Close its window, or end the process.", file=sys.stderr)
    return 1


def _middle_pose(config):
    lo, hi = config.limits.box_min, config.limits.box_max
    return (*((a + b) / 2 for a, b in zip(lo, hi)), *config.tool.orientation)


if __name__ == "__main__":
    sys.exit(main())
