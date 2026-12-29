"""Try a phone page from this repository on a real phone, with the fake robot.

    uv run python scripts/try_phones.py                            # the site's remote
    uv run python scripts/try_phones.py templates/phone-p5js-turns

Opens the bridge with the fake robot and serves the page to this Wi-Fi network.
Press Let phones in, in the bridge's window, and scan the code with a phone on
the same network. Closing the window ends everything.
"""

from __future__ import annotations

import argparse
import functools
import http.server
import signal
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

REPO = Path(__file__).resolve().parent.parent
CONFIG = REPO / "config" / "arm-a.example.toml"

sys.path.insert(0, str(REPO / "src"))
from ur_robot_bridge.config import PHONE_SERVER, load_config  # noqa: E402
from ur_robot_bridge.instance import running_status  # noqa: E402


class Page(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args) -> None:
        pass

    def end_headers(self) -> None:
        self.send_header("Cache-Control", "no-store")
        super().end_headers()


def wifi_address() -> str:
    """This computer's address on the network. Nothing is sent."""
    with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as s:
        try:
            s.connect(("192.0.2.1", 9))
            return s.getsockname()[0]
        except OSError:
            return "127.0.0.1"


def main() -> int:
    parser = argparse.ArgumentParser(description="Drive the fake robot from a phone.")
    parser.add_argument("page", nargs="?", type=Path, default=REPO / "site" / "remote", help="the page's folder")
    parser.add_argument("--server", default=PHONE_SERVER, help="the P5PhoneShare server")
    parser.add_argument("--port", type=int, default=8020, help="the phone page's port")
    parser.add_argument("--local", action="store_true", help="serve the page to this computer only")
    parser.add_argument("--no-window", action="store_true", help="run the bridge without its window")
    args = parser.parse_args()

    if not (args.page / "index.html").is_file():
        parser.error(f"There is no index.html in {args.page}")
    port = load_config(CONFIG).ports.http
    if running_status(port) is not None:
        print("A bridge is already running. Close it first.", file=sys.stderr)
        return 1
    host = "127.0.0.1" if args.local else wifi_address()
    pages = http.server.ThreadingHTTPServer((host, args.port), functools.partial(Page, directory=args.page))
    threading.Thread(target=pages.serve_forever, daemon=True).start()

    command = [sys.executable, "-m", "ur_robot_bridge", "--config", str(CONFIG), "--fake", "--phones", args.server, "--phone-page", f"http://{host}:{args.port}/"]
    bridge = subprocess.Popen(command + (["--no-window"] if args.no_window else []))
    signal.signal(signal.SIGTERM, lambda *_: sys.exit(0))
    try:
        while args.no_window and bridge.poll() is None:  # with a window, the code is in it
            phones = ((running_status(port) or {}).get("server") or {}).get("phones")
            if phones and phones.get("connected"):
                print(f"\nOpen this on your phone:\n{phones['link']}\n", flush=True)
                break
            time.sleep(0.2)
        return bridge.wait()
    except KeyboardInterrupt:
        return bridge.wait()  # Ctrl+C reached the bridge too, which stops the arm and quits
    finally:
        if bridge.poll() is None:
            bridge.send_signal(signal.SIGINT if sys.platform != "win32" else signal.SIGTERM)
            bridge.wait(timeout=20)
        pages.shutdown()


if __name__ == "__main__":
    sys.exit(main())
