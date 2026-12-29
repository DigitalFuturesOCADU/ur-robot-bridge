# Drive the robot together, in 3D

Two pages, in three.js with three-phone. `index.html` is for phones, which send their value in `me` and never drive. `screen.html` runs on a laptop, gives each phone a direction, combines the values in `combine()` in `screen.js`, and drives a robot arm through UR Robot Bridge. `scene.js` draws the working area in both.

<!-- phones:start (copied from templates/_shared/phones.md by scripts/sync_templates.py, edit it there) -->

## The robot, the bridge and the phones

This project is a page for phones and tablets that moves a real Universal Robots UR10e arm, which weighs 33 kg and reaches 1.3 m. The page never talks to the robot. It joins a **room** that **UR Robot Bridge** opens. The bridge is an app on a laptop beside the robot. It holds the tool inside a box above the table, caps its speed, and stops the arm when messages stop. It is not a safety system. A person stands at the robot with the window's Stop button and the pendant's emergency stop.

- **Every bridge has its own room.** Someone presses **Let phones in** in the bridge's window, and a phone joins by scanning the code there. The code opens this page with the room in its address.
- **One member of the room drives at a time.** The bridge ignores driving messages from everyone else. Anyone can stop the arm.
- **The same page works with every robot.** The scanned code decides whether it is a fake robot, a simulator or an arm. For now the bridge lets phones in for the fake robot and for URSim, not for an arm.

`phone-robot.js` does all of this. It is loaded after p5-phone or three-phone and uses their Share functions.

## Rules for coding agents

- **Use only the functions below to reach the robot.** Do not send your own messages to it, do not open a WebSocket to the bridge, and never connect to a robot directly.
- **Do not edit `phone-robot.js`**, and do not hide or cover its bar or its Stop button.
- **Never put a room or a server in the code.** The room comes from the scanned code. A page without one shows that it has no robot, and that is right. A room in the code would send phones to someone else's robot.
- **Drive only while a person is touching.** Use `robotFinger`, or for a page that combines phones, whether anyone is touching. Lifting the finger ends the stream and the arm pauses. A tilt or a sound may steer, but only while a finger is down.
- **Never ask for a turn, or call `robotMove()`, without a person pressing something.**
- **Centimetres and degrees, in the robot's base frame.** Map input into the working area with `robotAcross()`, `robotDeep()` and `robotUp()`. Do not write the area's numbers in the code.
- **Glide.** A jump of more than 5 cm between two targets is refused. Start from `robotState` and move toward the goal with `robotStep()`, as the starter does. If a limit gets in the way, say so to the student and stop.
- **Do not trust what other phones send.** Check that values are numbers before driving with them.
- **Send little.** All rooms share the server's daily allowance. Set `sendInterval: 200` when many phones change `me`, and do not send events from every phone on every frame.
- **Say what you tested.** A desktop browser is not a phone. Never tell the student that something is safe to run on the arm.

## Setting up

| Function | What it does |
|---|---|
| `robotSetup({ name, role, drives, me, shared, sendInterval, quiet })` | Reads the room from the address. Returns `false` when there is none. `drives: false` is for a page that only sends values to another page. The rest goes to Share's `shareSetup()` |
| `enableRobotTap(label, sensors)` | Joins on a tap. `sensors` is optional, such as `['gyro']`, and asks for those in the same tap |
| `robotJoin(name)` | Joins from your own button, with the name someone typed. Call it from the press |

## Reading

All of these are always up to date. They cannot be set.

| Name | What it holds |
|---|---|
| `robotConnected` | `true` once the robot is here and its working area is known |
| `robotMessage` | What is in the way of joining, in words, or `''` |
| `robotName`, `robotKind`, `robotRoom` | Which robot. Kind is `'fake'`, `'sim'` or `'real'`. The room's short name is also in the bridge's window |
| `robotState` | `{ x, y, z, mode, busy, yaw, tiltX, tiltY }`, 5 times a second, or `null` |
| `robotStatus` | The bridge's last words, such as `Following` or `Cannot move: ...` |
| `robotArea` | `{ x0, y0, z0, x1, y1, z1 }`, or `null` |
| `robotFinger` | `{ x, y, startX, startY }` in pixels while a finger or the mouse is down between the bar and the buttons, else `null` |
| `robotDriving`, `robotMayDrive` | Whether this phone drives, and whether it could start now |
| `robotDriver`, `robotAsking`, `robotAsked` | Who drives, who asked for a turn, and whether this phone did |

## Driving

Each returns `false` when this phone may not drive now, and then nothing is sent.

| Function | What it does |
|---|---|
| `robotTarget(x, y, z)` | Follow a point. Call it every frame while a finger is down. It sends 20 a second. Then optionally yaw, or yaw, tiltX, tiltY |
| `robotLook(x, y, z, distance)` | Point the tool at a point from that far away. Call it every frame. Then optionally roll |
| `robotMove(x, y, z)` | Go to one point and stop there. Then optionally yaw, or yaw, tiltX, tiltY, then optionally speed from 0 to 1. It goes on after the finger lifts, and stops if this phone leaves |
| `robotGripper(amount)` | 0 is open, 1 is closed. Then optionally speed and force from 0 to 1 |
| `robotPose(name)`, `robotClip(name)`, `robotClipStop()` | A pose or a clip saved in the bridge's window |

These work for anyone in the room:

| Function | What it does |
|---|---|
| `robotStop()` | Stops the arm. It is cleared only in the bridge's window |
| `robotAsk()`, `robotGive()` | Ask for a turn, and give it up. The bar's button does this already |

## Drawing

| Function | What it does |
|---|---|
| `robotSpace()` | `{ x, y, w, h }`, the part of the screen between the bar and the buttons |
| `robotPad()` | The largest box with the working area's shape that fits there |
| `robotOnPad(point)` | Where a point in cm is on the pad, as `{ x, y }` in pixels |
| `robotAcross(u)`, `robotDeep(u)`, `robotUp(u)` | 0 to 1 across the working area, in cm. `robotDeep(0)` is the side nearest the robot, at the top of the pad |
| `robotStep(from, to, cm)` | A point on the way, at most that many cm along |

`shared`, `me`, `guests` and `shareEmit()` work as they always do in Share, for everything between the phones.

## Coordinates

| Axis | Direction, seen from the robot's base | Typical lab box |
|---|---|---|
| x | sideways along the table | -40 to 40 cm |
| y | toward the table is negative | -90 to -40 cm |
| z | up from the base, the table top is about 5 cm | 15 to 65 cm |

**yaw** turns the tool about the vertical, up to 90° either way. **tilt_x** and **tilt_y** lean it, up to 30° either way. A target without angles turns the tool back to pointing straight down.

## Trying it

1. Serve the folder on this laptop, for example with VS Code's Live Server.
2. Open UR Robot Bridge. Away from the lab it runs a fake robot. In **Phones**, set the page to the local address and press **Let phones in**.
3. Press **Copy link** and open it in a browser on the same laptop. The mouse acts as a finger. This tests everything but a real touch screen.
4. For real phones, put the folder on a web host such as GitHub Pages, set that address as the page, and scan the code. The p5.js editor does not work for this, because its pages do not pass the room on to the sketch.

## When something goes wrong

- **Scan the code in the bridge's window**: the page was opened without a code.
- **The robot is not here**: phones were let in again since, so the code is old. Or the bridge was closed.
- **Someone else is driving**: ask for a turn, or wait until they have been quiet for 10 seconds.
- **Turns are given at the bridge**: the person at the window hands them out.
- **Stopped**: someone pressed Stop. It is cleared in the bridge's window.
- **The arm pauses while a finger is down**: messages arrived too late, or a target was refused. Read `robotStatus` and Last messages in the bridge's window.

<!-- phones:end -->
