# ur-robot-bridge spec

Draft 0.1, November 2026. Everything here is a proposal to edit. Items marked **(to test)** depend on behaviour nobody has confirmed on a UR10e yet.

## 1. Context

Two UR10e arms, 15 students, one semester. Students work in p5.js, three.js, TouchDesigner, Unity, Blender, and on ESP32 boards. The course focuses on inventing new kinds of human-robot interaction, so students should spend their time on sensing, mapping, and behaviour, not on robot plumbing.

Lab setup the bridge is designed around:

- Each arm has its own small network switch with no uplink and no link to the other arm.
- One student laptop plugs into an arm's switch at a time and drives that arm. Everyone else works unplugged against a simulator.
- Protection comes in three layers, hardest first. The robot's safety configuration on the pendant. Then the cable and pendant mode (Local mode until a supervised run). Then the bridge's own limits, which keep motion sensible but are not a safety measure.

## 2. Architecture

```
student sketch ──OSC / WebSocket──▶  bridge (one process)  ──RTDE──▶  UR arm or URSim
                ◀── state, touch ──   ├─ message servers
                                      ├─ limiter + filter + watchdog
                                      ├─ modes: follow, clip, idle
                                      ├─ UR driver (ur_rtde)
                                      └─ status window (pywebview)
```

Modules, roughly:

| Module | Job |
|---|---|
| `app.py` | Startup, single-instance check, window, shutdown order |
| `config.py` | Load and validate the config file |
| `messages.py` | Parse, validate, and encode messages |
| `servers.py` | OSC server and client, HTTP and WebSocket server, state publishing |
| `bridge.py` | Ties driver, motion gate, and modes together. Servo loop thread |
| `limits.py` | Workspace box, speed and acceleration caps, step limit, normalized-to-metres conversion |
| `rotation.py` | Axis-angle and quaternion helpers for turning the tool |
| `kinematics.py` | UR10e forward kinematics, so joint setpoints can be checked against the box |
| `clips.py` | Clip files, clip checks, and playback planning |
| `filters.py` | Target smoothing (One Euro filter or similar) |
| `watchdog.py` | Stop motion when targets stop arriving |
| `modes/follow.py` | Target following |
| `modes/clips.py` | Record and play clips and poses |
| `touch.py` | Turn force readings into push, tap, and lean events |
| `driver/ur.py` | The only module that imports `ur_rtde` |
| `driver/fake.py` | In-memory robot for tests and offline UI work |
| `web/` | Status window HTML, CSS, JS |
| `instance.py` | Find a running bridge, for the single-instance check, `--status` and `--stop` |
| `scripts/ursim.py` | Start, stop, and home URSim in Docker for development |

The driver is kept separate because it is good structure and makes the fake driver possible. It is not a plugin system for other robots.

## 3. Driver and motion

- `ur_rtde` `RTDEControlInterface` for motion, `RTDEReceiveInterface` for state. A robot accepts only one control client at a time, which the bridge owns.
- **Follow mode** streams filtered targets with `servoL` (or `servoJ` after IK) at a fixed loop rate. Starting values from the `ur_rtde` examples are a 500 Hz loop, `dt` 0.002, lookahead 0.1 s, gain 300. Community reports put workable ranges at lookahead 0.03 to 0.2 s and gain 100 to 2000. PolyScope 5.26 lowered the minimum lookahead to 0.01 s. The bridge runs at 250 Hz, `dt` 0.004, lookahead 0.1 s, gain 300. In URSim under emulation on an M-series Mac, a 25 s circle at up to 0.16 m/s had 19 late ticks in about 9,000 and no rejected setpoints. **(to test)** on a UR10e at course speeds.
- **Decided: `servoL` through `ur_rtde`.** `ur_rtde`'s control interface already runs a URScript program on the robot that reads each target from RTDE input registers and servos toward it, so a custom robot-side script would repeat that work. What a custom script would add is a robot-side stop when the laptop goes quiet, and `ur_rtde` has that too (see below).
- **Robot-side watchdog.** On connect the bridge calls `setWatchdog`. Every servo period sends either a `servoL` or a `kickWatchdog`. If the robot hears nothing for the watchdog period, because the bridge froze or was killed, the controller ends the control script with a protective stop (C207A0) and the arm stops. Kicks do not count while `servoStop` brakes, so the period must outlast the slowest stop. It is `max(1 s, 2 × max_speed / max_accel)`, 1 s with the defaults. A 100 ms period made every press of Stop at speed end in a protective stop. Without it, a killed bridge left the arm holding position with the control script still running. A protective stop then needs clearing on the pendant, which is intended: a bridge that died mid-motion needs a person to look.
- **Before driving, the bridge checks the robot is ready.** It reads robot and safety mode first and names the problem: emergency stop, protective stop, or brakes not released.
- **`ur_rtde` is not thread-safe.** Every driver call goes through the bridge's one lock. A test that called the driver from a second thread while the servo loop ran hung inside `ur_rtde`.
- **Clip recording** samples `getActualQ()` and `getActualTCPPose()` at 125 Hz. Recording by hand turns on `teachMode()` (freedrive). Recording from targets leaves follow mode running and keeps what the sender made the arm do. See section 4a.
- **Clip playback** streams `servoJ` through the motion gate: a slow joint move to the clip's start, then the recorded joint positions. It does not use `moveJ`, so every setpoint passes the same gate as follow mode. In URSim, playback stayed within 0.5 mm of the recorded path at full speed.
- **Stopping** uses `servoStop()` or `speedStop()` with a deceleration, then `stopScript()` on shutdown.
- **Protective stops** are reported in the window and sent to senders. The bridge never unlocks a protective stop by itself.

## 4. Limits, filter, watchdog

All values live in the config file. Defaults should be conservative. Proposed starting points, to tune on the real arm:

| Setting | Default | Notes |
|---|---|---|
| Workspace box | set per arm | Base frame, metres, min and max for x, y, z of the TCP |
| Table height | 0.052 m | Top of the work surface in the base frame. The box floor must sit above it |
| TCP offset | set per arm | Must match the active TCP on the pendant |
| Max TCP speed | 0.25 m/s | Below the 250 mm/s often used as a collaborative reference |
| Max TCP acceleration | 0.5 m/s² | |
| Approach speed | 0.05 m/s | Slow move to the first target, or to a far one after a stop |
| Max step per message | 0.05 m | Larger jumps while following are rejected, not clamped |
| Orientation | set per arm | The tool's resting orientation. `/target` can turn and tilt the tool from it. Without angles the tool returns to it along the shortest path |
| Max yaw | 90° (1.5708 rad) | How far `/target` may turn the tool around the vertical, either way |
| Max tilt | 30° (0.5236 rad) | How far `/target` may tilt the tool about the base x or y axis, either way |
| Max angular speed | 0.3 rad/s | Cap on how fast the tool turns. Half a turn takes about 11 s |
| Max angular acceleration | 1.0 rad/s² | |
| Watchdog timeout | 250 ms | No accepted target for this long means stop |
| Max joint speed | 0.5 rad/s | Each joint, for clips and poses |
| Max joint acceleration | 1.0 rad/s² | Each joint, for clips and poses |
| Filter | One Euro, tuned in UI | |

Targets outside the box are clamped to it, and the window shows that clamping happened. Angles past the yaw or tilt limit are held to it and counted as clamped too.

Tool angles are yaw, tilt x and tilt y in degrees, applied to the configured orientation. Yaw turns the tool around the vertical. Tilt x and tilt y lean it about the base x and y axes, applied after the yaw. With the tool pointing down, yaw 0 tilt 0 0 is the configured orientation. The tool turns toward new angles at the angular speed and acceleration caps, so a large change takes a few seconds. A tilted tool reaches less of the box, since the wrist sits further from the fingertips. Near the box corners a large tilt can meet a joint limit on the real arm.

The box limits the TCP, not the flange. On connect the bridge reads the robot's active TCP offset and refuses to drive if it differs from the config, because a box checked against the wrong point is wrong by the tool length.

How follow mode treats each target:

- **At the box faces.** Follow mode's motion profile knows the box. Near a face it keeps its speed toward that face low enough to stop before it, using a third of the acceleration cap per axis, so a target pushed past a face slides the tool along the face. Before this, the tool could coast a few microns past the face and the gate latched.
- **First target, or the first after a stop.** If it is within the step limit of the current TCP position, following starts. If it is further, the arm moves to it at the approach speed, and switches to normal speed once it is within the step limit. A target that keeps moving faster than the approach speed is never reached, so the arm keeps approaching slowly. The sender should hold still until the window says Following.
- **Tool outside the box.** Motion only starts from inside the box. If the tool is outside it, the bridge stops and latches with a message to move the tool inside with the teach pendant.
- **While following.** The step is measured against the last accepted target. A larger jump is rejected and counted in the window. Rejected targets do not feed the watchdog, so a sender that jumps and stays away stops the arm, and its next target starts a slow approach.
- **Watchdog stop.** Motion stops. The next target starts following again, using the rule for a first target.
- **Explicit stop.** `/stop`, the window's Stop button, a protective stop, or a lost connection stop motion and latch. Targets are ignored until `/resume` or the window's Resume button. A protective stop must also be cleared on the pendant first.

Every setpoint sent to the driver passes a final gate in `limits.py`. It checks the box, finite values, and the linear and angular speed and acceleration between setpoints. A failure there is a bug, so the gate stops the arm and latches.

### 4a. Clips and poses

A clip is joint positions sampled at 125 Hz while the arm moved, plus the TCP pose the robot reported with each. A pose is a clip with one sample. They are saved one JSON file each, named after the clip, in `clips.folder`.

- **Recording.** Only from the window, by the person at the laptop. Record by hand turns on freedrive. Targets are ignored meanwhile, and Stop ends freedrive so the arm holds. Record from targets keeps follow mode running. A recording is capped at `clips.max_seconds` (60 s). Still time at both ends is trimmed to 0.25 s when saved. A recording where the arm did not move is not saved.
- **Checks.** On save and again before playing, every sample must be inside the box, within joint range, recorded with the config's TCP, and consistent with the bridge's UR10e model (within 10 mm). A file that fails, for example because it was edited, is refused with the time of the first bad sample.
- **Joint setpoints and the gate.** The gate computes the TCP for each joint setpoint with the UR10e's nominal DH parameters, and checks it against the box and the TCP speed, acceleration, and angular caps. It also caps each joint's speed and acceleration. Before any joint motion the gate compares its model with the robot's own TCP pose and refuses if they differ by more than 10 mm. In URSim they agree to well under a micron. **(to test)** on a calibrated UR10e.
- **Planning.** Before a clip plays, every setpoint is computed and run through the gate's own checks. A clip that would go over a cap is slowed as a whole, which keeps its shape. The window and `/status` say which cap slowed it. Playback eases in and out over 0.5 s. The noise in hand-guided recordings is smoothed over 60 ms.
- **Getting to the start.** Playback waits for the arm to be still, then moves to the clip's first joint positions at the approach share of the joint speed cap, with the tool at no more than the approach speed. If that move would leave the box, the clip is refused.
- **Who has the arm.** One mode moves the arm at a time. `/clip/play` while following ends following without a stop. Targets are ignored while a clip plays. When the clip ends, the next target starts following with the usual first-target rule. `/clip/stop` stops and holds without latching. `/stop` latches as always.

## 5. Messages

Draft. Names and ranges are placeholders. OSC and WebSocket carry the same messages. WebSocket uses JSON with an `address` field and an `args` array.

| Direction | Address | Args | Meaning |
|---|---|---|---|
| In | `/target` | x y z (0 to 1), then optionally yaw, or yaw tilt_x tilt_y, in degrees | Tool position inside the workspace box, and its angle. Without angles the tool keeps the configured orientation |
| In | `/gripper` | amount (0 open, 1 closed), optional speed and force (each 0 to 1 of the configured caps, default 1) | Move the gripper fingers |
| In | `/gripper/open`, `/gripper/close` | optional speed and force (0 to 1) | Open or close fully |
| In | `/pose` | name | Move slowly to a saved pose |
| In | `/clip/play` | name, optional speed (above 0, up to 1, default 1) | Play a saved clip at that fraction of recorded speed |
| In | `/clip/stop` | | Stop and hold |
| In | `/stop` | | Stop all motion and latch |
| In | `/resume` | | Clear a latched stop |
| Out | `/state` | x y z (0 to 1), mode, busy, yaw, tilt_x, tilt_y (degrees) | Current tool position, status and angle |
| Out | `/gripper/state` | amount (0 open, 1 closed), holding, moving, ready (each 0 or 1) | Gripper fingers. Sent with `/state` when a gripper answers |
| Out | `/touch` | kind, force (N) | push, tap, or lean |
| Out | `/status` | text | Connection, protective stop, errors |

Each bridge drives one arm, so addresses carry no arm name.

Default ports, to confirm: OSC in 9000, OSC out 9001, HTTP and WebSocket 8765. All servers bind to localhost. Senders on other devices, such as an ESP32 or a phone, need a later opt-in `bind` setting that the window shows clearly.

- The WebSocket is at `ws://localhost:8765/ws`. `http://localhost:8765/status` returns a JSON snapshot of the bridge.
- `/state` goes out 30 times a second, to OSC out and to every WebSocket client. `/status` goes out when something changes. Repeated rejections and clamping are reported at most once a second.
- A malformed message gets a `/status` reply starting with `Error:` and causes no motion. Over WebSocket the reply goes to the sender only.
- `/clip/play` and `/pose` reply at once with `Getting ready to play "name"`. Then `/status` reports `Moving slowly to the start of "name"`, `Playing "name" at 0.80 of recorded speed`, and `Finished: "name"` or `At pose: "name"`. An unknown name gets an error listing the saved ones. `/state` has mode `clip` and busy 1 while a clip plays.

Any web page open in the student's browser can try to reach localhost. WebSocket connections are accepted from local pages (`http://localhost`, `http://127.0.0.1`), files opened from disk, the p5.js editor, programs that send no Origin header (TouchDesigner, Unity, Python), and origins listed in `network.allowed_origins`. Other origins are refused. Requests whose Host header is not localhost are refused too, which blocks DNS rebinding.

### 5a. Gripper

The arms carry a Robotiq 2F-140. The bridge drives it through the Robotiq Grippers URCap on the robot, which takes short text commands on port 63352. A thread of its own talks to the URCap and reads the gripper's state about 20 times a second, so a slow reply never holds up the servo loop. Only the latest command waits to be sent.

- **Caps.** `[gripper] max_speed` and `max_force` cap finger speed (m/s) and grip force (N). Messages ask for speed and force as 0 to 1, from the gripper's lowest setting up to the cap. Every move passes `GripperGate` in `limits.py`.
- **Stopping.** Any arm stop (`/stop`, the Stop button, a protective stop, a lost connection, the bridge quitting) stops a finger move where it is. A grip on an object is kept, so an arm stop does not release a held object. Opening is always a separate action.
- **While stopped.** Gripper messages from senders are ignored until `/resume`, like targets. The window's gripper buttons still work, so the person at the laptop can release a grip with the arm stopped.
- **Activation.** A Robotiq gripper must be activated after power-up, which opens and closes the fingers fully once. The bridge never activates it on its own. The window's Activate button or the pendant does.
- **Feedback.** `/gripper/state` reports the opening as the gripper measures it, whether the fingers stopped on an object, whether they are moving, and whether the gripper is ready for moves.
- **Testing.** URSim runs the URCap but has no gripper behind it, so it answers `?` and the window says so. Gripper behaviour is tested with a fake gripper and a stand-in URCap socket, and needs a hardware check. The register mapping is linear between Robotiq's published ranges for speed (30 to 250 mm/s) and force (10 to 125 N).

## 6. Status window and lifecycle

Lessons from PrimusV3, where a Python server and separate browser windows had separate lifetimes and needed heartbeats, browser profiles, idle-quit rules, and orphan recovery to stay in step.

- The window is a pywebview window inside the bridge process. Closing it stops motion, disconnects from the robot, and exits. No heartbeats.
- Every way out runs the same shutdown: stop the arm, stop the servers, end the robot program, disconnect. That covers the close button, Quit (Cmd+Q), Ctrl+C in the terminal, and `--stop`. All four were checked against URSim while the arm was following. On macOS, pywebview hands Ctrl+C to PyObjC, which ends the process without cleanup, so the bridge replaces that handler. **(to test)** on Windows.
- One bridge per laptop. Before connecting to the robot, the bridge asks the HTTP port whether a bridge is there, so a second bridge never takes the first one's control connection. It then names the problem and how to fix it: another bridge (close its window or run `--stop`), or a port held by another program. With a window, startup errors appear in a small window as well as the terminal, and the exit code is 1.
- `--status` prints what a running bridge is doing. `--stop` stops the arm and quits it. `--no-window` runs without a window, for the build smoke test and for terminals.
- Student sketches in their own browser connect over WebSocket but never control the bridge's lifetime.
- The window is a page served by the bridge at `/`, polling `/status` ten times a second. It shows the target (sim or robot) and address, connection state, robot mode and safety status, the status line, a 3D view (below), incoming message rate, WebSocket senders, clamping and rejection counts, the servo loop, config warnings, a gripper card (state, opening, Open, Close, a Close to slider, and Activate when needed), and a large Stop button. Space or Escape also press Stop. Resume is enabled only while stopped.
- The 3D view draws the arm from its joint positions, the workspace box, the table with a 10 cm grid, and the base axes. It shows the tool with its recent path, the latest target, where a clamped target was sent from, the clip's planned path while one plays, and drop lines to the table for height. Drag turns it, scroll zooms, and Top, Front and Side give flat views for reading positions. It is a plain canvas with no 3D library. `/status` carries `arm` (base, joints, flange and TCP points from the bridge's UR10e model), `target` (as sent, as accepted, the filtered goal, and its age) and the planned clip path.
- The filter can be tuned from the window while running. Changes are not saved. The window shows the `[filter]` lines to paste into the config.
- The window's Clips card records, saves, discards, saves poses, and plays saved clips with a speed slider. It shows the clips folder. While typing a name, Space types a space; Escape still stops.
- The page and its files are sent with `Cache-Control: no-cache`, so a browser or the window never runs an old page against a newer bridge.
- The window's buttons use POST requests under `/api/`. Only the bridge's own page, or programs that send no Origin header, may use them, and each request needs an `X-Bridge-Control` header. A page on another site, or a student's page on another localhost port, cannot stop, resume, retune or quit the bridge. Senders use `/stop` and `/resume` messages instead.
- The safety checksum is not available over RTDE, so the window does not show it. Check it on the pendant.

## 7. Config file

TOML, one file per arm, readable and diffable. It doubles as the record of each arm's bridge settings. Whether students may edit it is a course policy decision. Example shape:

```toml
[robot]
name = "arm-a"
host = "192.168.1.10"     # real arm, set by the instructor
sim_host = "127.0.0.1"    # URSim
target = "sim"            # "sim" or "robot"

[tool]
tcp_offset = [0.0, 0.0, 0.194, 0.0, 0.0, 0.0]   # must match the pendant's active TCP
orientation = [3.1416, 0.0, 0.0]               # fixed TCP orientation, axis-angle, tool pointing down

[limits]
table_z = 0.052           # work surface top in the base frame
box_min = [-0.4, -0.9, 0.15]
box_max = [0.4, -0.4, 0.65]
max_speed = 0.25
max_accel = 0.5
approach_speed = 0.05
max_step = 0.05
watchdog_ms = 250
max_angular_speed = 0.3
max_angular_accel = 1.0
max_joint_speed = 0.5
max_joint_accel = 1.0
max_yaw = 1.5708          # rad, 90 degrees
max_tilt = 0.5236         # rad, 30 degrees

[filter]
min_cutoff = 1.0
beta = 0.5
d_cutoff = 1.0

[servo]
rate_hz = 250
lookahead = 0.1
gain = 300

[ports]
osc_in = 9000
osc_out = 9001
http = 8765

[clips]
folder = "clips"          # relative to this file. Default ~/Documents/ur-robot-bridge/clips/<robot name>
max_seconds = 60

[gripper]
enabled = true
model = "2F-140"
max_speed = 0.1           # m/s, finger speed cap
max_force = 40.0          # N, grip force cap

[network]
bind = "127.0.0.1"
allowed_origins = []      # extra web pages allowed to open a WebSocket
```

## 8. Builds

- PyInstaller, one build per platform. macOS arm64 `.app` in a DMG. Windows x64 installer or zip.
- macOS signing follows the PrimusV3 V5 `PACKAGING.md` flow. Developer ID with hardened runtime and network entitlements, notarize, staple, DMG, then a `.sha256` written after stapling.
- Windows signing with the maintainer's certificate on the Windows machine.
- Credentials stay in the keychain or environment variables on the build machines. Never in the repo.
- A launch smoke test on every built app before publishing. It starts the app in `--no-window` mode against the fake driver, checks the HTTP status endpoint, and shuts it down.
- Also installable with `pip install ur-robot-bridge` for people who want to run it from Python.

## 9. Milestones

1. **Skeleton.** Package layout, config loading, fake driver, limiter, watchdog, unit tests.
2. **Messages.** OSC and WebSocket in and out, against the fake driver. Example p5.js sender.
3. **URSim.** UR driver against URSim. Follow mode end to end. Decide servoL streaming versus robot-side script.
4. **Window.** pywebview status window, lifecycle rules, single instance.
5. **Clips.** Record against URSim joint data, playback with start-pose move.
6. **Builds.** Signed macOS and Windows builds with smoke test.
7. **Hardware.** Supervised tests on a UR10e. Servo tuning, Local mode behaviour, touch thresholds.
8. **Examples.** Senders for TouchDesigner, Unity, phone tilt, ESP32. Agent-ready template for students.

## 10. Open questions

- Does Local mode on the pendant block `ur_rtde` control? **(to test)**
- Does `ur_rtde` need the pendant in Remote Control mode? **(to test)**
- ~~Does URSim run reliably on Apple Silicon?~~ Yes. URSim 5.26 runs under amd64 emulation in Docker Desktop and takes about a minute to start. See `scripts/ursim.py`.
- ~~servoL streaming or robot-side script?~~ `servoL` through `ur_rtde`, with its robot-side watchdog. See section 3.
- The robot's own tool acceleration briefly exceeded the 0.5 m/s² setpoint cap in URSim, peaking at 0.6 m/s² for under 0.15 s, once when the approach handed over to following and once when the sender stopped. Every setpoint was within the cap, so this comes from `servoL`'s tracking. Check on the arm whether it matters.
- One fixed tool orientation, or allow orientation targets later.
- Licence (MIT would match `ur_rtde`).
- ~~Is every corner of the example box reachable with the tool pointing down?~~ Not with the top at 0.8. URSim's inverse kinematics found no solution at y = -0.9 above z = 0.695 at the side corners. The top is now 0.65, which keeps the full table area and leaves about 45 mm of margin below that limit.
- Wrist 3 can wind toward its joint limit. Starting the bridge with the tool turned half a turn from the config orientation makes it turn half a turn, and repeated runs in URSim wound wrist 3 to 360° and a protective stop (C150A0). Start each session with wrist 3 near 0°. A start-up check could warn about this.
