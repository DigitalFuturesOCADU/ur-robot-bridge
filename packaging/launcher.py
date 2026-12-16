"""Entry point for the packaged app. PyInstaller builds from this file."""

import sys

from ur_robot_bridge.app import main

if __name__ == "__main__":
    sys.exit(main())
