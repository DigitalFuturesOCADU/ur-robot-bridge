# ur-robot-bridge spec

Draft 0.1, November 2026. Everything here is a proposal to edit. Items marked **(to test)** depend on behaviour nobody has confirmed on a UR10e yet.

## 1. Context

Two UR10e arms, 15 students, one semester. Students work in p5.js, three.js, TouchDesigner, Unity, Blender, and on Arduino and ESP32 boards. The course focuses on inventing new kinds of human-robot interaction, so students should spend their time on sensing, mapping, and behaviour, not on robot plumbing.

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
| `limits.py` | Workspace box, speed and acceleration caps, step limit, the motion and gripper gates |
| `units.py` | Centimetres and degrees for people, metres and radians for the code |
| `rotation.py` | Axis-angle and quaternion helpers for turning the tool |
| `kinematics.py` | UR10e forward kinematics, so joint setpoints can be checked against the box |
| `clearance.py` | How far the arm and gripper are from the table, from the joints |
| `clips.py` | Clip files, clip checks, and playback planning |
| `filters.py` | Target smoothing (One Euro filter or similar) |
| `watchdog.py` | Stop motion when targets stop arriving |
| `modes/follow.py` | Target following |
| `modes/clips.py` | Record, preview and play clips and poses |
| `touch.py` | Turn force readings into push, tap, and lean events (planned, not built) |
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
- **The pendant can take control.** In URSim, jogging on the Move screen works while the bridge is connected, and ends `ur_rtde`'s control script, as running a program or pressing stop on the pendant does. The bridge checks about ten times a second and stops with "The pendant took control", even while idle, so the next message is not refused for an unseen reason. Saving a pose works meanwhile, since it only reads the robot. Only the window's Resume clears this stop. It restarts the control script with `reuploadScript()`, waits for it to run, sets the watchdog again, and does not move the arm. A sender's `/resume` is refused. **(to test)** on the arm.
- **The speed slider does not slow servo motion.** In URSim, with the slider at 50%, a plain `moveL` took twice as long, but `servoL` and `servoJ` from the bridge kept their full speed. The robot trailed its setpoints further instead, about 15 mm at 100%, 32 mm at 50% and 57 mm at 25% during a 25 cm/s move. The bridge's own caps are what set the speed. The window warns while the slider is below 100%. **(to test)** on the arm.
- **Moves end when the robot gets there.** The robot always trails its setpoints, so a `/move`, `/pose` or clip holds its last setpoint until the tool is within 0.5 mm and 0.1° (joints within 0.06°), for up to 4 s, and only then reports `Arrived`, `At pose` or `Finished`. Before, a `/move` ended 0.3 mm short at 100% and 9 mm short at 50%. If the robot does not catch up in 4 s, the reply says how far short it stopped.

## 4. Limits, filter, watchdog

All values live in the config file, in centimetres and degrees. Defaults should be conservative. Proposed starting points, to tune on the real arm:

| Setting | Default | Notes |
|---|---|---|
| Workspace box | set per arm | Base frame, centimetres, min and max for x, y, z of the TCP |
| Table height | 5.2 cm | Top of the work surface in the base frame. The box floor must sit above it |
| TCP offset | set per arm | Must match the active TCP on the pendant |
| Max TCP speed | 25 cm/s | Matches the 250 mm/s often used as a collaborative reference |
| Max TCP acceleration | 50 cm/s² | |
| Approach speed | 5 cm/s | Slow move to the first target, or to a far one after a stop |
| Max step per message | 5 cm | Larger jumps while following are rejected, not clamped |
| Orientation | set per arm | The tool's resting orientation. `/target` can turn and tilt the tool from it. Without angles the tool returns to it along the shortest path |
| Max yaw | 90° | How far `/target` may turn the tool around the vertical, either way |
| Max tilt | 30° | How far `/target` may tilt the tool about the base x or y axis, either way |
| Max angular speed | 17°/s | Cap on how fast the tool turns. Half a turn takes about 11 s |
| Max angular acceleration | 57°/s² | |
| Watchdog timeout | 250 ms | No accepted target for this long means stop |
| Max joint speed | 28°/s | Each joint, for clips and poses |
| Max joint acceleration | 57°/s² | Each joint, for clips and poses |
| Filter | One Euro, tuned in UI | |

Targets outside the box are clamped to it, and the window shows that clamping happened. Angles past the yaw or tilt limit are held to it and counted as clamped too.

Tool angles are yaw, tilt x and tilt y in degrees, applied to the configured orientation. Yaw turns the tool around the vertical. Tilt x and tilt y lean it about the base x and y axes, applied after the yaw. With the tool pointing down, yaw 0 tilt 0 0 is the configured orientation. The tool turns toward new angles at the angular speed and acceleration caps, so a large change takes a few seconds. A tilted tool reaches less of the box, since the wrist sits further from the fingertips. Near the box corners a large tilt can meet a joint limit on the real arm.

**Working area.** The config's box is the full box, fixed while the bridge runs. Inside it the bridge keeps a working area, which starts as the full box and can only be the full box or smaller. Everything that checks the box checks the working area: clamping, the profile's braking, the gate, looking and clips. A smaller area is for a piece that needs less room, or to keep clear of something on the table. It is set from two corners in cm, at least 5 cm on each side, held inside the full box, and only while the arm is still with the tool (and any held object) inside the new area. The window's Working area card sets it, and senders use `/workspace/set` and `/workspace/reset`. Like Resume, the card goes through pywebview, not HTTP, so only a person at the window can make it larger again: a sender can shrink it further inside what the window set, and a sender's reset comes back to the window's area. It resets to the full box when the bridge starts. Looking measures its swing from the full box's centre, so a smaller area does not change which way the tool rests. Clips and poses are saved against the full box and checked against the working area when played, with a message saying which one they leave.

The box limits the TCP, not the flange. On connect the bridge reads the robot's active TCP offset and refuses to drive if it differs from the config, because a box checked against the wrong point is wrong by the tool length.

How follow mode treats each target:

- **At the box faces.** Follow mode's motion profile knows the box. Near a face it keeps its speed toward that face low enough to stop before it, using a third of the acceleration cap per axis, so a target pushed past a face slides the tool along the face. Before this, the tool could coast a few microns past the face and the gate latched.
- **First target, or the first after a stop.** If it is within the step limit of the current TCP position, following starts. If it is further, the arm moves to it at the approach speed, and switches to normal speed once it is within the step limit. A target that keeps moving faster than the approach speed is never reached, so the arm keeps approaching slowly. The sender should hold still until the window says Following.
- **Tool outside the box.** Motion only starts from inside the box. If the tool is outside it, the bridge stops and latches with a message to move the tool inside with the teach pendant.
- **While following.** The step is measured against the last accepted target. A larger jump is rejected and counted in the window. Rejected targets do not feed the watchdog, so a sender that jumps and stays away stops the arm, and its next target starts a slow approach.
- **Watchdog stop (Paused).** Motion stops without latching and the mode becomes `paused`. The window shows it in amber, since the arm moves again by itself when the next target arrives, using the rule for a first target. In all UI text and docs, "Stopped" needs Resume and "Paused" carries on by itself.
- **Stall (Paused).** If the servo loop has not run for longer than the watchdog timeout, the whole bridge stalled, for example on an overloaded computer. Messages queued up meanwhile, and they arrive in a burst once it runs again. The watchdog cannot catch this, since the first old target feeds it. So the bridge checks the gap from both threads, whichever runs first. A stream pauses, with the reason "The bridge stalled for 3.1 s, so targets sent meanwhile were dropped", and `/target` and `/look` are dropped for 0.5 s while the backlog drains. After that the next target starts a new run, as after a watchdog stop. A `/move` or a clip carries on, since each servo step moves the setpoint by at most one period whatever the gap. Tested by freezing the fake bridge mid-stream with SIGSTOP.
- **Turning at the start.** When following starts with the tool more than 15° from the orientation the target asks for, for example after freedrive or the pendant left it turned, the bridge says so once ("The tool turns 40° to its resting angle first, over a few seconds"), and the status text shows how far it has left to turn.
- **One point (`/move`).** The step between the pendant and streaming. `/move x y z` goes to one point in a straight line and stops there, like a MoveL. It uses follow mode's motion profile, box braking and the gate, so the same caps apply. The point is held to the box, and so are the angles. It runs at the approach speed (5 cm/s) unless the message gives a speed, a share of `max_speed`. It has no step limit, since it is one deliberate point at a known speed, and no sender watchdog, since it ends by itself. The reply is `Moving to [x, y, z] cm at 5 cm/s`, adding "held to the box" and a millimetre hint when the point was outside it. `/status` then reports `Arrived at [x, y, z] cm`. The 3D view draws the line while it moves. A new `/move` replaces the goal. A `/target` takes over from a move, with the usual first-target rule measured from the tool, and a `/move` ends following. `/move` is refused while a clip plays or a recording by hand is on. Stopping ends the move, and resuming does not carry it on.
- **Explicit stop.** `/stop`, the window's Stop button, a protective stop, or a lost connection stop motion and latch. Targets are ignored until the stop is cleared. A protective stop must also be cleared on the pendant first.
- **Who can clear a stop.** Chosen by the maintainer. A stop from a sender's `/stop` can be cleared by a sender's `/resume` or the window's Resume button. A stop from the window (button, Space or Escape), a protective stop, a lost connection, an internal error, or a gate refusal can only be cleared by the window's Resume button. A sender's `/resume` then gets `/status Cannot resume: Stopped at the window or by the robot (reason). Resume there`. If both kinds of stop happen before a resume, the window has to clear it.

Every setpoint sent to the driver passes a final gate in `limits.py`. It checks the box, finite values, and the linear and angular speed and acceleration between setpoints. A failure there is a bug, so the gate stops the arm and latches.

- **Joint check on `/target` and `/move`.** The robot solves its own inverse kinematics for `servoL`. The gate solves them too, with the bridge's UR10e model, starting from the joints of the last setpoint, so it knows what each setpoint asks of each joint. It stops the arm and latches if a setpoint is out of reach, would take a joint past ±360°, or would turn a joint faster than `limits.max_follow_joint_speed`, 90°/s. Within the caps that only happens near a straight arm. Across the course box at full tool speed, 99% of poses need under 85°/s, and the few over it are at the far top edge with the tool tilted.
- **Reach before starting.** A `/move`, or a `/target` that starts or jumps a run, is first walked along its straight line in 4 cm steps with the same model. If the arm cannot get there at that angle, cannot get there without its joints swinging round a straight arm, or would pass a joint's range, the message is refused with the reason and the arm does not start. A refused `/target` counts as rejected, as a jump does. The gate's per-setpoint check is the backstop.
- **Table clearance.** The box limits the gripper tip, so with the tool lying flat near the box floor a wrist could reach the table with the tip still inside. A `/look` at `110 -60 6` from 10 or 20 cm did this on the fake robot. `clearance.py` works out the height of the elbow, wrists and gripper from the joints. The arm's parts are balls fitted to Universal Robots' UR10e meshes, 6.7 to 7.7 cm in radius. The gripper is a set of corners that hold it at every opening, so the check does not depend on how far it is open.
  - **Before starting.** A `/target`, `/look` or `/move` whose path or end brings any part within 2 cm of the table is refused with the part and its height. It counts as rejected, and nothing latches.
  - **While moving.** At every setpoint, in every mode, the gate asks where the lowest part would be after braking from its speed now. If that is under 1 cm, it stops the arm and latches. The gap between 1 and 2 cm keeps a goal that was fine to start toward from tripping the gate on the way in.
  - **Clips and poses** are checked on save and before playing, and so is the way to their start.
  - **Starting close.** An arm left nearer than that, by hand or from the pendant, may move away from the table but not nearer.
  - **What it leaves out.** The table is a level surface with no edges, at `limits.table_z`. Nothing checks the arm against itself, its stand, objects or people. On a real arm with `gripper.enabled` off, only the arm is checked. **(to test)** the heights on the arm, against a ruler.
- **The model has to match.** `begin()` compares the model with the robot's TCP pose, as for clips, and refuses beyond 10 mm. In URSim, during a `/move`, the model's joints stay within 3° of the robot's, which lag their setpoint.

### 4a. Clips and poses

A clip is joint positions sampled at 125 Hz while the arm moved, plus the TCP pose the robot reported with each. A pose is a clip with one sample. They are saved one JSON file each, named after the clip, in `clips.folder`.

- **Recording.** Only from the window, by the person at the laptop. Record by hand turns on freedrive. Targets are ignored meanwhile, and Stop ends freedrive so the arm holds. Record from targets keeps follow mode running. A recording is capped at `clips.max_seconds` (60 s). Still time at both ends is trimmed to 0.25 s when saved. A recording where the arm did not move is not saved.
- **Checks.** On save and again before playing, every sample must be inside the box, within joint range, recorded with the config's TCP, and consistent with the bridge's UR10e model (within 10 mm). A file that fails, for example because it was edited, is refused with the time of the first bad sample.
- **Joint setpoints and the gate.** The gate computes the TCP for each joint setpoint with the UR10e's nominal DH parameters, and checks it against the box and the TCP speed, acceleration, and angular caps. It also caps each joint's speed and acceleration. Before any joint motion the gate compares its model with the robot's own TCP pose and refuses if they differ by more than 10 mm. In URSim they agree to well under a micron. **(to test)** on a calibrated UR10e.
- **Planning.** Before a clip plays, every setpoint is computed and run through the gate's own checks. A clip that would go over a cap is slowed as a whole, which keeps its shape. The window and `/status` say which cap slowed it. Playback eases in and out over 0.5 s. The noise in hand-guided recordings is smoothed over 60 ms.
- **Saving a pose.** A pose is the bridge's saved waypoint. Save pose keeps where the arm is now. If the tool is turned or tilted past the `/target` limits, the save still works and says so, since the next `/target` turns the tool back within them.
- **Getting to the start.** Playback waits for the arm to be still, then moves to the clip's first joint positions at the approach share of the joint speed cap, with the tool at no more than the approach speed. If that move would leave the box, the clip is refused.
- **Preview.** The window's Preview button makes the same plan as Play, from where the arm is, and sends nothing to the robot. The 3D view draws the tool's path and a see-through arm moving along it in real time, with a slider. The panel gives the time to the start and for the clip, the speed used and what slowed it, the tool's fastest moment, and the part that comes nearest the table. If Play would refuse, Preview gives the same reason. It works while stopped, and not while the arm moves or records. It closes when the arm moves, since the plan starts from where the arm was. Play plans and checks again. It is a window control, `/api/clip/preview`, not a message.
- **Who has the arm.** One mode moves the arm at a time. `/clip/play` while following ends following without a stop. Targets are ignored while a clip plays. When the clip ends, the next target starts following with the usual first-target rule. `/clip/stop` stops and holds without latching. `/stop` latches as always.

### 4b. Looking

The arm behaves like a desk lamp. A sender gives a point to look at, and the whole arm turns and reaches so that a chosen tool axis points at it from a set distance. The sender does not say where the tool goes. The bridge works that out, in `look.py`.

- **Tool frame.** The origin is the gripper tip, the TCP at the centre of the fingertip pads. Its x, y and z axes are the TCP frame's, with z straight out of the fingers. Which way x and y face depends on how the gripper is mounted on the flange **(to check on the arm)**. The 3D view draws all three at the tool, red, green and blue, with the look axis longer, so students pick the axis that lines up with their object without knowing the frame.
- **Look axis.** One of +x, -x, +y, -y, +z, -z, default `look.axis` in the config, +z. It describes the object in the gripper, so it is a setting, not part of each motion message. The window has a picker, and senders use `/look/axis`. It resets to the config when the bridge starts.
- **Where the tool goes.** On the line from a pivot `look.pivot_height` above the base, 90 cm by default, to the look point, `distance` short of the look point. Distances are measured from the gripper tip. The pivot was first planned at the shoulder (18 cm up), but from there things on the table put the tool down on the box floor, turned about 70°. From 90 cm the tool hovers above the table and looks down at them, turned 38 to 49°, like a lamp head. The arm reaches toward what it looks at. When the look point moves around the table the base swings to follow, when it moves away the arm stretches, and when it moves closer the arm pulls back. The tool is held to the box like any target. If the look point is out of reach, the tool stops at the box and re-aims from there, and that counts as clamped.
- **Which way the tool turns.** The tool turns with the base, as a lamp's head does. Its resting orientation is the configured one, turned around the vertical by how far the look point is around the base from the box centre, up to `limits.max_yaw`. From there it takes the smallest turn that points the look axis at the look point. So the gripper keeps the same relation to the arm as it swings, the same message gives the same pose, and wrist 3 does not wind up. An optional roll, in degrees, turns the tool around the look axis, held to `limits.max_yaw`.
- **Aiming on the way.** The tool trails its goal while it moves, so each servo tick re-aims from where the setpoint is now. The tool keeps looking at the point as it travels, instead of turning to an aim meant for somewhere else.
- **The wrist's dead spot.** Pointing the flange along the shoulder's axis, sideways to the arm, puts wrist 2 at 0. There, small turns of the tool need fast turns of wrists 1 and 3. Looking sideways at people runs into this often. The aim keeps the flange at least 25° from that axis, and a turn that would cut across it goes round it instead, 20° at a time. The look then misses by up to 25°, and Last messages says "aim held off the wrist's dead spot". The joint check still stops the arm if a joint would turn too fast.
- **Limits.** Look targets go through the same watchdog, filter, step limit, speed and acceleration caps and reach check as `/target`, applied to the tool position the bridge works out. A look point that moves fast makes the tool position jump, which is refused like a jumping target. How far the tool may turn from its resting orientation is held to `limits.max_look_turn`, 90° as set by the maintainer, so the arm can point sideways at people. An aim past it is pulled to the limit and counted as clamped.
- **Object length.** How far the held object reaches past the gripper tip along the look axis, in centimetres, default `look.object_length`, 0, set with the look axis. With a length set, the gate checks the object's end as well as the gripper tip against the box, in every mode: following, looking, `/move` and clips. The box is convex, so both ends inside means the whole object is. Goals keep the end 1 mm inside the box. While the tool turns, follow mode brakes against the box the end allows through the rest of the turn, plus room for the tool to catch up as the end swings. The length cannot change while the arm moves, or where the end would be outside the box.
- **Look point.** In centimetres in the robot base frame, like `/target`, and allowed outside the box so the arm can look at a person beyond the table. Only the tool and the object are held to the box.

Messages, stateless like `/target`:

| Address | Args | Meaning |
|---|---|---|
| `/look` | lx ly lz (look point, cm), distance (cm from the gripper tip), optional roll (degrees) | Reach toward the look point and point the look axis at it. Stream it like `/target` |
| `/look/axis` | axis (`+x` to `-z`), optional object length (cm) | Set the look axis and object length until changed |

Two variants could follow if students need them. `/aim x y z lx ly lz` would fix the tool's position and only turn it. `/orbit` would place the tool on a sphere around the look point by azimuth and elevation.

### 4c. Centimetres and degrees for people

Chosen by the maintainer. Everything people see or write uses centimetres and degrees. The code stays in metres and radians, matching `ur_rtde`, and converts once at each boundary.

- **Messages.** `/target x y z` is in centimetres in the robot base frame, the same axes and origin as the pendant's Base view, which shows millimetres. So `/target 0 -65 40` is 65 cm out from the base and 40 cm up. It replaces 0 to 1 in the box. Targets outside the box are clamped as now. `/state` reports the tool in the same centimetres. Look points, look distances and object lengths are centimetres too. Angles stay in degrees.
- **The window** shows centimetres, including the box's corners, so students can see the numbers to send.
- **The config file** is in centimetres, centimetres per second and degrees: `box_min = [-40, -90, 15]`, `max_speed = 25`, `max_yaw = 90`. A config written in metres would put the box within a few centimetres of the base, so loading refuses one whose box is smaller than 10 cm on any side, and says the units changed.
- **Inside.** Clip files and `/status` JSON stay in metres and radians. They are files and data for the bridge, not for people to type. `units.py` holds the conversions, used by message parsing, config loading and status text.
- **Rounded defaults.** The angular defaults were 0.3 rad/s, 1 rad/s² and 0.5 rad/s for joints. In degrees they round down to 17°/s, 57°/s² and 28°/s, slightly tighter than before.

## 5. Messages

The student version is the website's Messages page, [site/messages.html](site/messages.html). Keep the two in step. OSC and WebSocket carry the same messages. WebSocket uses JSON with an `address` field and an `args` array.

| Direction | Address | Args | Meaning |
|---|---|---|---|
| In | `/move` | x y z in cm, then optionally yaw, or yaw tilt_x tilt_y, in degrees, then optionally a speed (above 0, up to 1 of the speed cap) | Go to one point in a straight line and stop there, like a MoveL. Default speed is the approach speed, 5 cm/s |
| In | `/target` | x y z in cm in the robot base frame, then optionally yaw, or yaw tilt_x tilt_y, in degrees | Tool position, clamped to the workspace box, and its angle. Without angles the tool keeps the configured orientation |
| In | `/look` | lx ly lz (look point, cm), distance (cm from the gripper tip), optional roll (degrees) | Reach toward the look point and point the look axis at it, like a desk lamp. Streamed like `/target`. See section 4b |
| In | `/look/axis` | axis (`+x` `-x` `+y` `-y` `+z` `-z`), optional object length (cm) | Which tool axis looks, and how far a held object reaches along it. Refused while the arm moves |
| In | `/gripper` | amount (0 open, 1 closed), optional speed and force (each 0 to 1 of the configured caps, default 1) | Move the gripper fingers |
| In | `/gripper/open`, `/gripper/close` | optional speed and force (0 to 1) | Open or close fully |
| In | `/pose` | name, optional speed (above 0, up to 1 of the speed caps) | Move to a saved pose in joint space, like a MoveJ. Default is the approach speed |
| In | `/clip/play` | name, optional speed (above 0, up to 1, default 1) | Play a saved clip at that fraction of recorded speed |
| In | `/clip/stop` | | Stop and hold |
| In | `/stop` | | Stop all motion and latch |
| In | `/resume` | | Clear a stop a sender made with `/stop`. Other stops are cleared in the window |
| Out | `/state` | x y z (cm, base frame), mode, busy, yaw, tilt_x, tilt_y (degrees) | Current tool position, status and angle |
| Out | `/gripper/state` | amount (0 open, 1 closed), holding, moving, ready (each 0 or 1) | Gripper fingers. Sent with `/state` when a gripper answers |
| Out | `/touch` | kind, force (N) | push, tap, or lean (planned, not built) |
| Out | `/status` | text | Connection, protective stop, errors |
| In | `/workspace` | | Ask for the working area |
| In | `/workspace/set` | two corners, x y z and x y z (cm) | Make the working area smaller, inside the full box and inside any area set in the window. Refused while the arm moves or with the tool outside it |
| In | `/workspace/reset` | | The working area set in the window, or the full box if none was |
| Out | `/workspace` | min x y z, max x y z (cm) | The working area, which is the full box unless made smaller. Sent to each WebSocket sender on connect, and in answer to `/workspace`, `/workspace/set` and `/workspace/reset` |

Each bridge drives one arm, so addresses carry no arm name.

Default ports, to confirm: OSC in 9000, OSC out 9001, HTTP and WebSocket 8765. All servers bind to localhost. A board reaches the bridge through a program on the laptop, over USB or Bluetooth, as `examples/arduino` does. A phone joins a room that the bridge opens, section 5b. Senders on the network that cannot do that, such as an ESP32 on Wi-Fi, need a later opt-in `bind` setting that the window shows clearly.

- The WebSocket is at `ws://localhost:8765/ws`. `http://localhost:8765/status` returns a JSON snapshot of the bridge.
- `/state` goes out 30 times a second, to OSC out and to every WebSocket client. `/status` goes out when something changes. Repeated rejections and clamping are reported at most once a second.
- A malformed message gets a `/status` reply starting with `Error:` and causes no motion. Over WebSocket the reply goes to the sender only.
- `/clip/play` and `/pose` reply at once with `Getting ready to play "name"`. Then `/status` reports `Moving slowly to the start of "name"`, `Playing "name" at 0.80 of recorded speed`, and `Finished: "name"` or `At pose: "name"`. An unknown name gets an error listing the saved ones. `/state` has mode `clip` and busy 1 while a clip plays.

Any web page open in the student's browser can try to reach localhost. WebSocket connections are accepted from local pages (`http://localhost`, `http://127.0.0.1`), files opened from disk, the p5.js editor, programs that send no Origin header (TouchDesigner, Unity, Python), and origins listed in `network.allowed_origins`. Other origins are refused. Requests whose Host header is not localhost are refused too, which blocks DNS rebinding.

### 5a. Gripper

The arms carry a Robotiq 2F-140. The bridge drives it through the Robotiq Grippers URCap on the robot, which takes short text commands on port 63352. A thread of its own talks to the URCap and reads the gripper's state about 20 times a second, so a slow reply never holds up the servo loop. Only the latest command waits to be sent.

- **Caps.** `[gripper] max_speed` and `max_force` cap finger speed (cm/s) and grip force (N). Messages ask for speed and force as 0 to 1, from the gripper's lowest setting up to the cap. Every move passes `GripperGate` in `limits.py`.
- **Stopping.** Any arm stop (`/stop`, the Stop button, a protective stop, a lost connection, the bridge quitting) stops a finger move where it is. A grip on an object is kept, so an arm stop does not release a held object. Opening is always a separate action.
- **While stopped.** Gripper messages from senders are ignored until `/resume`, like targets. The window's gripper buttons still work, so the person at the laptop can release a grip with the arm stopped.
- **Activation.** A Robotiq gripper must be activated after power-up, which opens and closes the fingers fully once. The bridge never activates it on its own. The window's Activate button or the pendant does.
- **Feedback.** `/gripper/state` reports the opening as the gripper measures it, whether the fingers stopped on an object, whether they are moving, and whether the gripper is ready for moves.
- **Testing.** URSim runs the URCap but has no gripper behind it, so it answers `?` and the window says so. Gripper behaviour is tested with a fake gripper and a stand-in URCap socket, and needs a hardware check. The register mapping is linear between Robotiq's published ranges for speed (30 to 250 mm/s) and force (10 to 125 N).

### 5b. Phones

A phone joins a **room** on a P5PhoneShare server, from the [p5-phone](https://github.com/npuckett/p5-phone) repository, and the bridge joins it too, over an outgoing connection. The bridge opens no port for this. The plan and the reasons are in [docs/PHONES_PLAN.md](docs/PHONES_PLAN.md).

- **Where it works.** The fake robot, and URSim on the same computer. The code refuses an arm, and a simulator's setting that leads to another computer counts as an arm.
- **Opening.** Only the window's Let phones in opens a room, or `--phones` in a run without a window. Every room is new. Its name is made from a secret key, and a server that knows room owners uses the key to show phones which member is the robot.
- **One driver.** `seat.py` holds who drives. The first to touch drives, or the window gives turns. Messages that move the arm count from the driver only, and go through `Bridge.handle` like any sender's.
- **Listening.** The bridge listens to this laptop or to phones, not both. The arm stops at each switch.
- **Stopping.** Anyone in the room can stop, and only the window clears it. The arm also stops when the driver leaves, loses the connection or loses the turn, and when the bridge loses the room.
- **Late targets.** A `/target` or `/look` from a phone carries the phone's time. One that comes 0.2 s later than that phone's usual is dropped.
- **Messages.** Phones can send `/target`, `/look`, `/move`, `/pose`, `/clip/play`, `/clip/stop`, `/gripper`, `/gripper/open`, `/gripper/close` and `/stop`, and `/drive/ask` and `/drive/give` for turns. They get `/state` 5 times a second, `/status` and `/workspace`.
- **Pages.** `templates/_shared/phone-robot.js` is the phone's side. The site's `remote/` and each phone starter carry a copy.

## 6. Status window and lifecycle

Lessons from PrimusV3, where a Python server and separate browser windows had separate lifetimes and needed heartbeats, browser profiles, idle-quit rules, and orphan recovery to stay in step.

- The window is a pywebview window inside the bridge process. Closing it stops motion, disconnects from the robot, and exits. No heartbeats.
- Every way out runs the same shutdown: stop the arm, stop the servers, end the robot program, disconnect. That covers the close button, Quit (Cmd+Q), Ctrl+C in the terminal, and `--stop`. All four were checked against URSim while the arm was following. On macOS, pywebview hands Ctrl+C to PyObjC, which ends the process without cleanup, so the bridge replaces that handler. **(to test)** on Windows.
- One bridge per laptop. Before connecting to the robot, the bridge asks the HTTP port whether a bridge is there, so a second bridge never takes the first one's control connection. It then names the problem and how to fix it: another bridge (close its window or run `--stop`), or a port held by another program. With a window, startup errors appear in a small window as well as the terminal, and the exit code is 1.
- `--status` prints what a running bridge is doing. `--stop` stops the arm and quits it. `--no-window` runs without a window, for the build smoke test and for terminals. Without a window, a stop that only the window can clear needs a restart.
- Student sketches in their own browser connect over WebSocket but never control the bridge's lifetime.
- The window is a page served by the bridge at `/`, polling `/status` ten times a second. It shows the target (sim or robot) and address, connection state, robot mode and safety status, the status line, a 3D view (below), incoming message rate, WebSocket senders, clamping and rejection counts, the servo loop, config warnings, a gripper card (state, opening, Open, Close, a Close to slider, and Activate when needed), and a large Stop button. Space or Escape also press Stop. Resume is enabled only while stopped.
- The Working area card sets a smaller box inside the full one, with Set area and Full box buttons. The 3D view draws the full box dashed around a smaller working area, and keeps the camera on the full box.
- The 3D view draws the arm from its joint positions, the whole work surface from `[table]` with a 10 cm grid, the workspace box with its outline on the table, and the base axes. The table's edges are numbered in centimetres. The box's floor corners carry their x and y, and one upright edge its two z values. The gripper is drawn from outlines traced from Robotiq's CAD, opening with the real one. With `gripper.enabled` off it is drawn open on URSim and the fake robot, and left out on a real arm. It shows the tool with its recent path, the latest target, where a clamped target was sent from, the clip's planned path while one plays, and drop lines to the table for height. Drag turns it, scroll zooms, and Top, Front and Side give flat views for reading positions. It is a plain canvas with no 3D library. `/status` carries `arm` (base, joints, flange and TCP points from the bridge's UR10e model), `target` (as sent, as accepted, the filtered goal, and its age) and the planned clip path.
- Under the tool readout, a second line shows the tool as the pendant's Move screen does with Feature: Base, in millimetres with the rotation vector RX RY RZ in degrees. Students can match it against the pendant. URSim's pendant opened on Feature: View and showed RX RY RZ in radians. **(to check the unit and orientation settings on the lab pendants)**
- While the pendant has control, the status detail says students may jog and save poses, and that Resume hands control back without moving the arm. While the speed slider is below 100%, a warning under the status says the bridge does not slow down with it.
- Try a point sends one `/move` from the window, with x y z in cm, an optional yaw and a speed choice. It shows the exact message text first, so students see what a sketch would send. It starts filled with the tool's position. It goes through `/api/move` and `Bridge.handle`, the same path as a sender's message, so all the same checks apply.
- Last messages lists the 10 most recent messages, newest first, with their arguments as sent and what the bridge did: moved, held to the box, refused and why, ignored while stopped. A stream of `/target` or `/look` collapses into one row with a count. Messages from the window are marked.
- The poses and clips table shows where each one ends, in cm with yaw and tilt. Each pose has a Copy /move button, which copies it as a `/move` message to paste into a sketch.
- An Instructor section, collapsed by default, holds the filter tuning, the ignored and error counters, the OSC out port and the servo loop. The filter can be tuned there while running. Changes are not saved. It shows the `[filter]` lines to paste into the config.
- The window's Poses and clips card records, saves, discards, saves poses, and previews and plays saved clips with a speed slider. It shows the clips folder. While typing a name, Space types a space; Escape still stops.
- The page and its files are sent with `Cache-Control: no-cache`, so a browser or the window never runs an old page against a newer bridge.
- The window's buttons use POST requests under `/api/`. Only the bridge's own page, or programs that send no Origin header, may use them, and each request needs an `X-Bridge-Control` header. A page on another site, or a student's page on another localhost port, cannot stop, retune or quit the bridge. Senders use `/stop` and `/resume` messages instead.
- Resume and the working area are not on HTTP. The window's Resume button and Working area card call the bridge through pywebview's `js_api` (`window_api.py`), which only the window's own page can reach. Headers and Origin can be faked by any local program, so an HTTP resume would let a script clear a stop someone made at the window. The page opened in an ordinary browser shows everything but cannot resume.
- The safety checksum is not available over RTDE, so the window does not show it. Check it on the pendant.

## 7. Config file

TOML, one file per arm, readable and diffable. It doubles as the record of each arm's bridge settings. Students do not edit it (maintainer's decision), so the resting orientation and the box values stay out of student material. The window shows the box corners in centimetres for them.

`--config` names the file. Without it, the bridge reads `arm.toml` from its settings folder (`~/Library/Application Support/ur-robot-bridge/` on macOS, `%APPDATA%\ur-robot-bridge\` on Windows), where an instructor puts it on each lab laptop. With no file there, it starts the fake robot with the example config bundled in the package, and the window says so. The packaged app is always opened this way, and also logs to `bridge.log` in that folder.

Example shape:

```toml
[robot]
name = "arm-a"
host = "192.168.1.10"     # real arm, set by the instructor
sim_host = "127.0.0.1"    # URSim
target = "sim"            # "sim" or "robot"

[tool]
tcp_offset = [0.0, 0.0, 19.4, 0.0, 0.0, 0.0]   # cm and degrees, must match the pendant's active TCP
orientation = [180.0, 0.0, 0.0]                # resting orientation, axis-angle in degrees, tool pointing down

[limits]
table_z = 5.2             # cm, work surface top in the base frame
box_min = [-40.0, -90.0, 15.0]
box_max = [40.0, -40.0, 65.0]
max_speed = 25.0          # cm/s
max_accel = 50.0          # cm/s^2
approach_speed = 5.0      # cm/s
max_step = 5.0            # cm
watchdog_ms = 250
max_angular_speed = 17.0  # degrees/s
max_angular_accel = 57.0  # degrees/s^2
max_joint_speed = 28.0    # degrees/s
max_joint_accel = 57.0    # degrees/s^2
max_follow_joint_speed = 90.0  # degrees/s, each joint, /target and /move
max_yaw = 90.0            # degrees
max_tilt = 30.0           # degrees
max_look_turn = 90.0      # degrees, how far /look may turn the tool from its resting angle

[table]                   # the work surface, centred on the base. Drawn in the window, not a limit
size = [244.0, 244.0]     # cm along x and y
hole = 24.0               # cm, diameter of the hole around the base

[look]
pivot_height = 90.0       # cm above the base, where /look's line starts
axis = "+z"               # tool axis that points at the look point
object_length = 0.0       # cm a held object reaches past the gripper tip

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
max_speed = 10.0          # cm/s, finger speed cap
max_force = 40.0          # N, grip force cap

[network]
bind = "127.0.0.1"
allowed_origins = []      # extra web pages allowed to open a WebSocket

[phones]
enabled = true            # false hides the window's Phones section
# server = "https://..."  # the P5PhoneShare server. The default is in config.py
# page = "https://..."    # the page the code opens. Default: the site's remote
```

## 8. Builds

- `packaging/build.py`, PyInstaller one-folder builds, one per platform, built on that platform. macOS arm64 `.app` in a DMG. Windows x64 per-user installer and zip. `packaging/README.md` has the commands.
- Built with uv's own Python, which runs on macOS 11 and later. The build refuses any binary that needs a macOS newer than 12, which a Homebrew Python does.
- macOS signing follows the PrimusV3 V5 `PACKAGING.md` flow. Developer ID with hardened runtime and network entitlements, notarize, staple, DMG, then a `.sha256` written after stapling. Info.plist carries a local network usage string, since macOS asks before an app reaches the lab network.
- Windows signing with Azure Artifact Signing on the Windows machine, as in PrimusV3.
- Credentials stay in the keychain or environment variables on the build machines. Never in the repo.
- A launch smoke test on every built app before publishing, on the signed app for a release. It opens the app through LaunchServices on macOS, once with `--no-window` and once with the window, always with `--fake` and the bundled example config. Each time it checks `/status` reports the fake robot and the window's page is served, then asks the app to quit.
- Releases are on GitHub, tagged `v<version>`, with the DMG and its `.sha256`. The Windows build waits for a Windows machine, early 2027.
- Planned: `pip install ur-robot-bridge` for people who want to run it from Python. Not published yet.

## 9. Milestones

1. **Skeleton.** Package layout, config loading, fake driver, limiter, watchdog, unit tests.
2. **Messages.** OSC and WebSocket in and out, against the fake driver. Example p5.js sender.
3. **URSim.** UR driver against URSim. Follow mode end to end. Decide servoL streaming versus robot-side script.
4. **Window.** pywebview status window, lifecycle rules, single instance.
5. **Clips.** Record against URSim joint data, playback with start-pose move.
6. **Builds.** Signed macOS and Windows builds with smoke test.
7. **Hardware.** Supervised tests on a UR10e. Servo tuning, Local mode behaviour, touch thresholds.
8. **Examples.** Senders and a starter template for p5.js, Processing, TouchDesigner, Unity, Blender, Python and three.js, each template with an `AGENTS.md` for coding agents. A skill in `skills/ur-robot-bridge` gives agents the same guide in any project, and a script that checks a program against the fake robot by reading `/status`. Arduino examples over USB and Bluetooth go through a program on the laptop. ESP32 on Wi-Fi waits for the opt-in network setting and a test on the lab network. Phones have their own starters, section 5b.

## 10. Open questions

- Does Local mode on the pendant block `ur_rtde` control? **(to test)**
- Does `ur_rtde` need the pendant in Remote Control mode? **(to test)**
- ~~Does URSim run reliably on Apple Silicon?~~ Yes. URSim 5.26 runs under amd64 emulation in Docker Desktop and takes about a minute to start. See `scripts/ursim.py`.
- ~~servoL streaming or robot-side script?~~ `servoL` through `ur_rtde`, with its robot-side watchdog. See section 3.
- The robot's own tool acceleration briefly exceeded the 0.5 m/s² setpoint cap in URSim, peaking at 0.6 m/s² for under 0.15 s, once when the approach handed over to following and once when the sender stopped. Every setpoint was within the cap, so this comes from `servoL`'s tracking. Check on the arm whether it matters.
- ~~One fixed tool orientation, or allow orientation targets later.~~ `/target` takes yaw and tilt in degrees. `/look` points a chosen axis at a point, section 4b.
- ~~Looking: how far may the tool turn from its resting orientation?~~ 90°, set by the maintainer, so the arm can point sideways at people. A new limit for looking. The `/target` tilt limit stays 30°.
- ~~Looking: metres or centimetres?~~ Centimetres, and everything people see or write moves to centimetres. See section 4c.
- ~~Looking: where does the lamp's line start?~~ 90 cm above the base, set per arm as `look.pivot_height`. Chosen by the maintainer.
- ~~Should `/move` run to its end after the sender goes quiet?~~ Yes, as `/pose` does, with `/stop`, the window's Stop and the robot-side watchdog still in force. Decided by the maintainer. See section 4.
- ~~Who may clear a stop pressed at the window or by the robot?~~ Only the window. See section 4.
- ~~Which orientation does the window's pendant readout use?~~ The rotation vector RX RY RZ in degrees, unless the lab pendants are set to something else.
- ~~Does the pendant's speed slider scale `servoL` and `servoJ` from `ur_rtde`?~~ Not in URSim. They keep full speed and trail further behind. See section 3. **(to confirm on the arm)**
- ~~Can students jog from the pendant's Move screen while the bridge holds the control connection, then Save pose in the window?~~ Yes in URSim. Jogging ends the bridge's control script, the bridge stops and says so, Save pose works, and the window's Resume takes control back. See section 3. **(to confirm on the arm)**
- Do the lab pendants show RX RY RZ in radians, as URSim's does? If so, the window's pendant line should match.
- Licence (MIT would match `ur_rtde`).
- ~~Is every corner of the example box reachable with the tool pointing down?~~ Not with the top at 0.8. URSim's inverse kinematics found no solution at y = -0.9 above z = 0.695 at the side corners. The top is now 0.65, which keeps the full table area and leaves about 45 mm of margin below that limit.
- Wrist 3 can wind toward its joint limit. Starting the bridge with the tool turned half a turn from the config orientation makes it turn half a turn, and repeated runs in URSim wound wrist 3 to 360° and a protective stop (C150A0). Start each session with wrist 3 near 0°. The bridge now warns at start-up when wrist 3 is more than 180° from 0°.
