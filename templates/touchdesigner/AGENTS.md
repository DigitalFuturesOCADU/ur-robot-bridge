# TouchDesigner project for UR Robot Bridge

A TouchDesigner network that moves a robot arm through UR Robot Bridge over OSC. `ur_bridge_starter.tox` holds it in a Base COMP, saved with TouchDesigner 2025.33070. The Python lives in three DATs inside it, copied from the `.py` files in this folder: `send_target` (an Execute DAT), `buttons` (a Panel Execute DAT) and `oscin1_callbacks` (the OSC In DAT's callbacks). `README.md` lists the operators and their parameters. The motion comes from `next_target()` in `send_target`, which returns a point in centimetres or `None`.

<!-- bridge:start (copied from templates/_shared/bridge.md by scripts/sync_templates.py, edit it there) -->

## The robot and the bridge

This project drives a real Universal Robots UR10e arm, which weighs 33 kg and reaches 1.3 m. The program you write never talks to the robot. It sends short messages to **UR Robot Bridge**, an app running on the same laptop. The bridge holds the tool inside a box above the table, caps its speed, and stops the arm when messages stop. It is not a safety system. A person stands at the arm with the window's Stop button and the pendant's emergency stop.

Open the bridge app before running this project. On a laptop without an arm, it runs a fake robot that moves exactly as told and draws it in its window, so everything can be tried away from the lab.

## Rules for coding agents

- **Only send the messages listed below.** Never invent an address, and never connect to the robot directly: no `ur_rtde`, no RTDE, no ports 29999, 30001 to 30004, and no robot IP address. Everything goes through the bridge on this laptop.
- **Never edit the bridge's config or try to get around its limits** (box, speed, step size, watchdog). If a limit gets in the way, say so to the student and stop.
- **Centimetres and degrees, in the robot's base frame.** Not metres, not millimetres. The pendant shows millimetres, so divide its numbers by 10. Most of the box has negative y: the table is in front of the robot, in the -y direction.
- **Map inputs into the box the bridge reports.** It sends the box as `/workspace` when a WebSocket connects, and in reply to `/workspace` over OSC. Do not hard-code a bigger range. Points outside are held at the nearest face of the box.
- **Stream `/target` or `/look` at 20 to 60 messages a second**, at a steady rate, in small steps. A jump of more than 5 cm between two targets is refused. Stop sending to pause the arm. After a quarter of a second with no targets it pauses where it is.
- **The first target after a start or a pause may be far away.** The arm goes to it slowly, at 5 cm/s, and follows normally once it is close. A stream that keeps moving faster than that is never caught, so start the path from the tool's position in `/state`, or hold the first point until the mode is `follow`.
- **The arm trails a stream** by a few centimetres, more when it moves fast, because the bridge smooths targets. To end a stream at a point, keep sending that point until `/state` shows the tool there. Stopping as soon as the last point is sent leaves the arm short of it.
- **Use `/move` for single points.** Wait for `/status` to say `Arrived` before sending the next one. Catch it as the message comes in: another `/status` follows at once, so a program that only looks at the latest text now and then misses it. `busy` in `/state` also goes back to 0. A new `/move` replaces the one under way.
- **Smooth noisy input** (cameras, sensors, audio) before sending it, for example with a moving average or `lerp` toward the new value. Jittery targets make a jittery arm.
- **Always give the person a way to stop.** A Stop button or the space bar that sends `/stop`. A Resume button may send `/resume`, which clears only a stop this program made. Never send `/resume` automatically.
- **Show what the robot is doing.** Read `/state` and `/status` and show the mode and the last status text somewhere the person can see it.
- **One program drives at a time.** Two programs sending targets at once fight over the arm.
- **Test against the fake robot first**, and keep the window open to see the box and the last messages.

## Coordinates

| Axis | Direction, seen from the robot's base | Typical lab box |
|---|---|---|
| x | sideways along the table | -40 to 40 cm |
| y | toward the table is negative | -90 to -40 cm |
| z | up from the base, the table top is about 5 cm | 15 to 65 cm |

The box is set per arm. Always use the one the bridge reports, as above.

The tool angle is in degrees, starting from fingers pointing straight down. **yaw** turns the tool about the vertical, up to 90° either way, positive anticlockwise seen from above. **tilt_x** and **tilt_y** lean it about the base x and y axes, up to 30° either way.

A `/move` or `/target` without angles turns the tool back to its resting angle, 0 0 0. To keep the angle the tool has now, read yaw, tilt_x and tilt_y from `/state` once at the start and send them with every point.

## Messages

| Send | Arguments | What it does |
|---|---|---|
| `/move` | x y z, then optionally yaw, or yaw tilt_x tilt_y, then optionally speed | Go to one point in a straight line and stop there. Default 5 cm/s. Speed is 0 to 1 of the 25 cm/s cap |
| `/target` | x y z, then optionally yaw, or yaw tilt_x tilt_y | Follow a live stream of points, 20 to 60 a second |
| `/look` | look point x y z, distance, optionally roll | Point the tool at a point from that far away, like a desk lamp. Stream it like `/target`. Low points past the edge of the box can be refused, because a wrist would be at the table |
| `/look/axis` | `+x` `-x` `+y` `-y` `+z` `-z`, optionally object length | Which tool axis looks, and how far a held object reaches past the gripper tip. Only while the arm is still |
| `/pose` | name, optionally speed | Go to a pose saved in the bridge's window |
| `/clip/play` | name, optionally speed | Play a clip recorded in the window |
| `/clip/stop` | | Stop a clip and hold |
| `/gripper` | amount (0 open, 1 closed), optionally speed and force | Move the fingers |
| `/gripper/open`, `/gripper/close` | optionally speed and force | Open or close fully |
| `/stop` | | Stop the arm |
| `/resume` | | Clear a stop made by a `/stop` message. A stop made at the window or by the robot stays |
| `/workspace` | | Ask for the working area |
| `/workspace/set` | x0 y0 z0 x1 y1 z1 | Make the working area smaller, only while the arm is still and with the tool inside |
| `/workspace/reset` | | Back to the full working area |

| Receive | Arguments | When |
|---|---|---|
| `/state` | x y z, mode, busy (0 or 1), yaw, tilt_x, tilt_y | 30 times a second. Mode is idle, move, approach, follow, paused, clip, record or stopped |
| `/status` | text | When something changes, and in reply to every message except `/target`, `/look` and the `/workspace` messages, which get `/workspace` back unless refused. For example `Moving to ...`, `Arrived at ...`, `Cannot move: ...` |
| `/gripper/state` | amount, holding, moving, ready | With `/state`, when a gripper is fitted |
| `/workspace` | min x y z, max x y z | When a WebSocket connects, and in reply to the `/workspace` messages |

## Connecting

- **WebSocket** at `ws://localhost:8765/ws`. Each message is JSON text, `{"address": "/move", "args": [10, -65, 40]}`. Replies come back the same way.
- **OSC** over UDP to port 9000 on `127.0.0.1`. The bridge sends `/state`, `/status` and the rest back to port 9001. Send numbers as floats.

Both only work on this laptop. The bridge does not listen to other computers or phones. Phones and tablets join a room that the bridge opens, and a page for them starts from a phone starter instead of this one. An Arduino or ESP32 board reaches it through a program on this laptop, which reads the board over USB or Bluetooth and sends the messages. The program must stop sending when the board goes quiet, so the arm pauses.

## When something goes wrong

- Read the last `/status` text, and the **Last messages** list in the bridge's window, which says what the bridge did with each message.
- `Stopped` means someone pressed Stop, or the robot stopped itself. A stop made at the window or by the robot is cleared only in the window.
- `Paused` means targets stopped arriving. Send them again.
- Nothing happens: check the bridge is open and connected, the address and port, and that numbers are in centimetres.

<!-- bridge:end -->

## TouchDesigner notes

- Send with `send(address, *values)` in `send_target`, which calls the OSC Out DAT's `sendOSC(address, [values])` with every value as a float. Put x, y and z in one message. Never use an OSC Out CHOP for motion: it sends each channel as its own address, which the bridge does not read.
- Change the motion in `next_target()`. Keep the `drive`, `stop` and `resume` buttons. Drive starts off: `onStart()` and `onCreate()` turn it off when the project opens or the `.tox` is dropped in, and nothing should move the arm until the person turns it on. Only send `/resume` from the resume button.
- `onFrameStart()` runs once per TouchDesigner frame, so the send rate follows the cook rate. It sends at most every 0.03 s, about 30 targets a second at 60 fps. Keep that limit, and send targets only from `onFrameStart()`, never from CHOP Execute or Parameter Execute callbacks that fire on every change. If the project drops below about 20 fps the arm moves unevenly, and a frame longer than a quarter of a second pauses it.
- Start slowly. When drive turns on far from the first point, the bridge approaches at 5 cm/s and only follows once the tool is within 5 cm, so a first motion faster than that is never caught. The starter's circle runs at about 3 cm/s for this reason.
- Map inputs into `box()`, which reads the box the bridge sent in reply to `/workspace`. OSC has no connection, so `send_target` asks every 2 seconds until the reply arrives. Do not hard-code a bigger box.
- Read a CHOP with `op('name')['channel'].eval()`. Noise and LFO CHOPs give about -1 to 1, so map and clamp them into the box. Smooth jittery CHOPs (Filter or Lag CHOP) before reading them.
- Replies arrive in `onReceiveOSC(dat, rowIndex, message, byteData, timeStamp, address, args, peer)` in `oscin1_callbacks`, which writes them to the `robot` Table DAT with `show(name, value)`. Keep that table visible to the person.
- Only one program can listen on UDP port 9001 at a time. If the OSC In DAT receives nothing, a Processing sketch, Max patch or another project may be holding the port.
- All operators sit in the same network and the scripts find each other by name (`op('send_target').module`). Rename an operator and the scripts must change too.
- For one point at a time, send `/move` instead and wait for a `status` row that starts with `Arrived` before the next.
- Keep the `.py` files, the DATs and the `.tox` in step. If you change a DAT, copy its text back to the file, then right-click the `ur_bridge_starter` COMP, choose Save Component .tox, and save over `ur_bridge_starter.tox`. The DATs are not synced to the files, so the `.tox` works on its own.
