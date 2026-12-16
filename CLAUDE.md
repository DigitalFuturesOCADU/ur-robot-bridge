# CLAUDE.md

Working rules for coding agents in this repo. Read SPEC.md before writing code, and docs/DECISIONS.md before changing direction.

## What this project is

ur-robot-bridge is a desktop app (Python core, HTML status window in a native pywebview window) that receives OSC and WebSocket messages from creative coding tools and drives one Universal Robots e-Series arm through `ur_rtde`. It is for a university course where art and design students build experimental human-robot interactions. It is UR-only by decision. Do not add abstraction layers for other robot brands.

## Hard rules

1. **Never connect to a real robot.** Agents only run code against the fake driver or URSim. Do not add, guess, or use robot IP addresses other than localhost or the URSim container. A human promotes code to hardware.
2. **Do not loosen limits.** Never raise default speed, acceleration, workspace box, step limit, or watchdog values in config or code without the maintainer asking. Tightening is fine.
3. **Every motion path goes through the limiter.** No code may send a motion command to the driver except through `limits.py` and the watchdog. Add a test whenever a new message type can cause motion.
4. **Stopping wins.** On any error, lost connection, window close, or missing messages, stop motion first, then report. Shutdown must call the driver's stop before disconnecting.
5. **Units are SI and robot-native inside the code.** Metres, radians, seconds, newtons. Poses are `[x, y, z, rx, ry, rz]` in the robot base frame, rotation as an axis-angle vector, matching `ur_rtde`. Everything people see or write (messages, the window, the config file) uses centimetres and degrees, in the robot base frame. Those are converted in one place at each boundary (message parsing, config loading, the window's status), and nothing else in the code sees them.
6. **This is not a safety system.** Do not describe the bridge as making the robot safe, in code comments, UI text, or docs.

## Stack

- Python 3.12, `ur_rtde` 1.6.x (MIT), `python-osc`, a WebSocket server, `pywebview` 6.x for the window, PyInstaller for builds.
- Targets: macOS arm64 and Windows x64 only.
- UI is plain HTML, CSS, and JS served by the bridge on localhost. No frontend framework unless the maintainer asks.

## Testing

- Unit tests use a fake driver and must not need a robot, a simulator, or network access.
- Integration tests run against URSim in Docker (`universalrobots/ursim_e-series`, `ROBOT_MODEL=UR10`). Mark them so they can be skipped where Docker is not available.
- URSim does not simulate force or contact. Anything touching the force sensor or force mode is tested with recorded or synthetic sensor data, and flagged as needing a hardware check.

## Writing style for docs and UI text

Concise and plain. No em-dashes. Avoid sentences that open with a colon followed by a stack of clauses.

## Where things are

- SPEC.md: architecture, messages, config, lifecycle, builds, milestones.
- docs/DECISIONS.md: decisions made so far and why.
- docs/LAB_SETUP.md: arm checks, network, and safety configuration workflow for the lab.
- docs/research/: the research reports behind these decisions.
