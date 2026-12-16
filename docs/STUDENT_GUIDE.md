# Student guide

On the pendant you drove the arm by hand and saved waypoints. The bridge lets a program do the same thing. First you send one point at a time, then a stream of points made by your own code.

Every message is listed in [MESSAGE_CARD.md](MESSAGE_CARD.md).

## 1. From the pendant to the bridge

The bridge uses the same coordinates as the pendant's Move screen with **Feature: Base**. It is the same origin, the same axes, and the same tool point (the TCP, at the gripper tip).

- **Centimetres, not millimetres.** The pendant shows mm. Divide by 10. Pendant X -650 mm is x -65 in a message.
- **The workspace box.** The bridge only moves the tool inside a box above the table. A point outside is held at the box's nearest face, and the reply says so. The window shows the box in the 3D view and in numbers under it. The box itself is set by the instructor, but you can make it smaller for your piece: a working area, in the window or with `/workspace/set x0 y0 z0 x1 y1 z1`. Your sketch can always ask for the current one with `/workspace`.
- **Tool angle as yaw and tilt.** In degrees, starting from fingers pointing straight down.
  - **yaw** turns the tool about the vertical. Positive is anticlockwise seen from above. Up to 90° either way.
  - **tilt_x** and **tilt_y** lean the tool about the base x and y axes. Up to 30° either way.

The pendant shows the tool angle as RX RY RZ, a rotation vector. Near fingers-down, a small turn can flip its signs and change all three numbers, which is why messages use yaw and tilt instead. The window shows both, so you can compare. With the lab's resting orientation:

| Message angles (yaw, tilt_x, tilt_y) | Pendant RX RY RZ |
|---|---|
| 0, 0, 0 (fingers down) | 180°, 0°, 0° |
| 45, 0, 0 | 166.3°, 68.9°, 0° |
| -90, 0, 0 | 127.3°, -127.3°, 0° |
| 0, 20, 0 | -160°, 0°, 0° |

Photos of the gripper at each of these are to come.

## 2. Start the bridge and read the window

Open **UR Robot Bridge**. On macOS, install it from the DMG by dragging it to Applications. A Windows version is to come.

On your own laptop it runs a **fake robot**, and the window says so under the arm's name. The fake robot moves exactly as told, so you can try everything without the arm. In the lab, the arm's laptop has the arm's settings, and the same app drives the real arm. The first time it connects, macOS asks whether it may use the local network. Allow it.

The window has:

- **The status line.** What the arm is doing, in words: Idle, Moving, Arrived, Following, Looking, Paused, Stopped.
- **Arm and workspace.** A 3D view of the arm, the box, the tool and your latest point. With `/look`, also the look point and the tool's x, y and z. Under it, the tool's position in cm with yaw and tilt, and the **Pendant** line, which is the same pose as the pendant would show it.
- **Try a point.** Type x, y, z and send it as a `/move`.
- **Working area.** A smaller box inside the full one, if your piece needs less room or something sits on the table. The full box stays dashed around it.
- **Looking.** Which tool axis `/look` points, and the length of the object the gripper holds.
- **Last messages.** The last ten messages that arrived, and what the bridge did with each one. Look here first when the arm does not do what you expected.
- **Poses and clips.** Waypoints and recorded motions saved in the window.

## 3. Send one point

`/move x y z` goes to one point in a straight line and stops there, like a MoveL. Add yaw, or yaw tilt_x tilt_y, for the tool angle. Add a speed from 0 to 1 at the end, as a share of the 25 cm/s cap. Without a speed it moves at 5 cm/s.

```
/move 10 -65 40              go to x 10, y -65, z 40 cm, fingers down
/move 10 -65 40 45           the same point, tool turned 45°
/move 10 -65 40 0 0.4        fingers down, at 0.4 of the cap (10 cm/s)
/move 10 -65 40 45 0 15 0.4  turned 45°, tilted 15° about y, at 0.4
```

1. **From the window.** In Try a point, press Use tool position, change z by 10, and press Send /move. Watch the line in the 3D view and the countdown in the status line.
2. **From a sketch.** Open [examples/p5js/send-one-point](../examples/p5js/send-one-point/). It sends the same message over a WebSocket and shows the replies.

The bridge answers every `/move` on `/status`:

- `Moving to [10.0, -65.0, 40.0] cm at 5 cm/s` when it starts.
- `Arrived at [10.0, -65.0, 40.0] cm` when it gets there. The arm holds still until the next message.
- `Cannot move: ...` with the reason when it will not go, for example when the point is out of the arm's reach at that angle.

A new `/move` while one is under way replaces it. To visit points in order, send the next one after `Arrived` comes back. [examples/p5js/slow-generator](../examples/p5js/slow-generator/) does this with a new point every two seconds.

## 4. Stream points

`/target x y z` (with the same optional angles) is for live input such as the mouse, a camera or a sensor. Send it steadily, 20 to 60 times a second. The arm follows smoothly, within the speed caps.

- **When the stream stops, the arm pauses.** No `/target` for a quarter of a second pauses the arm where it is. It carries on when targets come back. `/move` does not need this, since it is one message.
- **A jump of more than 5 cm between two targets is refused.** Live input should move in small steps.
- **A first target far from the tool starts a slow approach.** Hold the input still until the status line says Following.

[examples/p5js/follow-mouse](../examples/p5js/follow-mouse/) streams the mouse position.

## 5. Look at things

`/look lx ly lz distance` points the arm at a point, like a desk lamp. You give the point to look at and how far from it the gripper tip should stay, in cm. The bridge works out where the tool goes. It reaches toward the point along a line from 90 cm above the base, and turns so the look axis points at it. Add a roll in degrees at the end to turn the tool around the look axis.

```
/look 0 -70 6 25         look at something on the table, from 25 cm away
/look 120 -60 150 60     look at someone's head beside the table, from 60 cm
/look 0 -70 6 25 45      the same as the first, rolled 45°
```

- **Stream it like `/target`.** Send it 20 to 60 times a second. When the stream stops, the arm pauses. Move the look point smoothly, since a jump in where the tool goes is refused.
- **Pick the look axis for your object.** In the window's Looking card, the 3D view draws the tool's x, y and z in red, green and blue. Pick the one that points the way your object should. +z points straight out of the fingers. A sketch can set it with `/look/axis +x`.
- **Set the object's length.** If your object reaches past the gripper tip, type how far in cm and press Set length, or send `/look/axis +z 12`. The bridge then keeps the object's end in the box too, in every mode. Change these only while the arm is still.
- **The look is not always exact.** The tool stays in the box, turns at most 90° from fingers down, and keeps its wrist away from a position where it would have to spin. When any of these holds the look back, Last messages says which.

## 6. Poses and clips

- **A pose is a saved waypoint.** Move the arm to where you want it, then press Save pose in the window and give it a name. To get it there, use Try a point, or jog on the pendant as in step 1. Jogging takes control from the bridge, which stops and says so. Save your poses, then press Resume in the window to hand control back. Resume does not move the arm. `/pose name` goes back there, like a MoveJ, at 5 cm/s or at a speed from 0 to 1. The table shows where each pose ends, and Copy /move gives the same point as a `/move`.
- **A clip is a recorded motion.** Record it by guiding the arm by hand, or from the targets a sketch sends. `/clip/play name` plays it, `/clip/stop` stops it.

A new `/pose` replaces the one under way, like `/move`. To visit poses in order, wait for each one to arrive:

```js
const route = ["home", "left", "right", "home"];
let next = 0;

function goNext() {
  if (next < route.length) send("/pose", [route[next++]]);
}

// in socket.onmessage, for /status messages:
if (msg.args[0].startsWith("At pose")) goNext();
```

## 7. Stopping

- **Stop in the window** (the button, or Space) stops the arm. Only the window's Resume clears it.
- **`/stop` from your sketch** stops the arm too. Your sketch can clear its own stop with `/resume`.
- **When the robot stops itself**, after a protective stop, a lost connection, or a point the bridge will not send, the status line says why. Fix the cause, then press Resume in the window.
- **When someone jogs on the pendant**, the bridge stops too. Press Resume in the window to hand control back.
- **The pendant's speed slider does not slow the bridge.** Keep it at 100%. The window warns when it is lower.
- **The emergency stop on the pendant** is always there. Know where it is before you run anything.

## 8. Start your own project

[templates/](../templates/) has a starter for each tool: p5.js, Processing, TouchDesigner, Unity, Blender, Python and three.js. Copy the folder for your tool and work in the copy. Each starter connects to the bridge, shows what the arm is doing, has a Stop, and only drives after you turn Drive on. You change one function, the one that makes the next point.

Each starter also has an `AGENTS.md`. It tells a coding agent such as Claude Code, Codex or Cursor how the bridge works: the messages, centimetres and degrees, the box, how fast to send, and what never to do. Keep it in your project folder, and the agent reads it before writing code. [examples/](../examples/) has finished sketches for each tool to learn from.

**The bridge is not a safety system.** It keeps the tool in a box, caps speed, and stops when messages stop, but it runs on a laptop and can be wrong. Safety comes from the robot's own safety settings, the lab's risk assessment, and someone at the arm watching. Run new code against the fake robot first, then on the arm with an instructor.
