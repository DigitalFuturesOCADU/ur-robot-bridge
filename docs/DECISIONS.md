# Decisions

Decisions made during planning in November 2026, with the reasoning, so later work does not reopen them by accident.

| Decision | Why |
|---|---|
| UR e-Series only, no multi-robot driver layer | A generic layer designed from one robot fits the next one badly, and hides UR features the course needs (force sensor, freedrive, protective stop handling). Forking for another brand is easy. |
| Name `ur-robot-bridge`, with a non-affiliation note in the README | Clear about which robot it is for. The note avoids implying it is an official Universal Robots product. |
| Python core with `ur_rtde` | `ur_rtde` is the best maintained route to UR arms. MIT licence, wheels for macOS arm64 and Windows x64, control loops in C++ underneath. No maintained UR library exists for Node, Rust, or the browser. |
| HTML status window inside a pywebview window | Keeps the HTML and JS approach from PrimusV3, but the window belongs to the bridge process. Closing it ends the program, which removes the heartbeat and orphan problems PrimusV3 had to solve. |
| macOS arm64 and Windows x64 only | Intel Macs excluded. The `ur_rtde` Intel Mac wheel was uncertain and the lab does not need it. |
| One laptop per arm on a separate switch | Matches the earlier lab setup. The cable is a visible gate. Each arm accepts only one control client anyway. |
| The bridge is not a safety system | It runs on an editable laptop. Real limits come from the robot's safety configuration on the pendant, which remote programs cannot change, plus supervision. |
| Robot code is developed against URSim or a fake driver | Agents and students should not reach a real arm while developing. Hardware runs are supervised. |
| Signing follows the PrimusV3 V5 packaging flow | It already works with the maintainer's credentials. |
| PolyScope 5 first, update arms to 5.26 LTS | 5.26 is supported to the end of 2027, fixes CVE-2026-8153 and the remote-command safety issue, and runs on CB5.0 to CB5.6 boxes. PolyScope X needs a CB5.6 box and removes the Dashboard Server. |
| A far target starts a slow approach, a far jump while following is rejected | Rejecting every far target would leave the arm stuck at startup and after a stop. Measuring the step against the last accepted target keeps live jumps out, and the watchdog turns a sender that stays away into a stop and a fresh approach. |
| After a watchdog stop the next target resumes following | Senders that pause or only send on change should not need a manual restart. Explicit stops, protective stops, and lost connections latch until Resume. |
| The workspace box limits the TCP, and the bridge checks the robot's TCP on connect | The table top sits at z = 0.052 m and the gripper adds about 0.19 m. A box checked against the flange would let the fingers reach below the table. |
| Clips that leave the box are refused, clips that are too fast are slowed | A joint-space recording cannot be clamped to a box in any meaningful way. Slowing keeps the shape of the motion. |
| Message addresses have no arm name | One bridge drives one arm, so the same sender works on either arm. |
| Servers bind to localhost by default | Senders on other devices are an opt-in for later milestones. |
| A final gate in `limits.py` checks every setpoint | Follow mode and clip playback compute setpoints differently. One check at the driver boundary catches a bug in either. |
| WebSocket connections are checked by Origin, and HTTP requests by Host | Any page in a student's browser could otherwise drive the arm through localhost. Local pages, files, the p5.js editor, and native programs stay allowed without setup. |
| Follow mode streams `servoL` through `ur_rtde`, with no custom robot-side script | `ur_rtde`'s control script already servos from RTDE registers on the robot. A custom script would repeat that and add URScript to maintain. Measured in URSim in December 2026. |
| The robot-side watchdog is on, with a period longer than the slowest stop | If the bridge freezes or is killed, the robot ends the control script and stops by itself. Without it, the arm held position with the script still running. The protective stop that follows is wanted, because someone should look. At 10 Hz it also tripped on every Stop at speed, so the period is now derived from the speed and acceleration caps, 1 s by default. |
| The window polls `/status` instead of using the WebSocket | The window and the bridge share a process, so polling at 10 Hz costs little, keeps the page simple, and does not count the window as a sender. |
| Window controls are separate from sender messages and only work from the bridge's own page | Stop and Resume are available to senders as messages already. Quitting and retuning the filter belong to the person at the laptop. |
| One shutdown path for every way out | The close button, Quit, Ctrl+C and `--stop` all stop the arm first, then end the robot program and disconnect. Leaving without that left the robot program running until the watchdog raised a protective stop. |
| The tool turns to the configured orientation under its own speed and acceleration caps | URSim and the arms may start with the tool turned. Snapping to the config orientation in one setpoint would be a fast wrist move. |
| Motion starts only from inside the box, and says so | Pulling the tool in from outside would move it through space nobody checked. The message tells students to use the pendant. |
| The example box top is 0.65 m, down from 0.8 m | With the tool pointing down, the far top corners at 0.8 were out of the UR10e's reach in URSim. Lowering the top keeps the full table area students work over. |
| Clips play back in joint space with `servoJ`, through the gate | Replaying joints gives the arm the shape it had when recorded, and avoids the fast joint moves `servoL` can make near a wrist singularity. Sending `servoJ` setpoints instead of `moveJ` keeps every motion behind the same gate. |
| The gate checks joint setpoints with the bridge's own UR10e model, and checks the model against the robot first | The box limits the TCP, so joint setpoints need forward kinematics. Asking the robot for each one would be too slow at 250 Hz. Comparing the model with the robot's reported TCP before moving catches a wrong arm model or TCP. |
| A clip is planned and checked in full before it moves | Finding a cap problem halfway through would stop the arm mid-clip. Planning first lets the bridge slow the whole clip instead, or refuse it before anything moves. |
| Recording is a window control, not a message | Freedrive lets the arm be pushed, which should only start when someone is at the laptop next to it. Senders can play and stop clips. |
| Two ways to record: by hand in freedrive, or from targets | Freedrive is how students teach a gesture. Recording from targets keeps a motion a sketch made, and is how clips are tested in URSim, which cannot be pushed. |
| A pose is a clip with one sample | `/pose` reuses the clip files, checks and approach move, with nothing new to maintain. |
| Clips go in ~/Documents/ur-robot-bridge/clips/<arm> by default | Students can find, copy and share the files. Keeping one folder per arm stops a clip recorded on one arm from being played on the other by accident. |
| The 3D view is a plain canvas, not three.js | It needs a box, a stick arm, a few points and lines. A hand-written projection is about 300 lines with no vendored library, and keeps the no-framework rule. |
| Follow mode's profile brakes for the box faces, not only the gate | The gate refusing an out-of-box setpoint is right, but follow mode should never produce one. Students push targets against the box all the time. |
| Tool angles ride on `/target` as yaw, tilt x and tilt y, in degrees | The maintainer chose degrees over 0 to 1, since students read them easily. Turn and tilt cover nodding and leaning gestures. Full orientation (axis-angle or quaternions) is hard to reason about and reaches wrist limits quickly. Radians take over in `messages.py`. |
| Yaw up to 90° and tilt up to 30° either way by default | Wide enough for gestures. Larger tilts shrink the reachable box and bring the wrist near its limits. Both are config values that warn when loosened. |
| The gripper is driven through the Robotiq URCap's socket, not URScript | The URCap is already on the arms for the pendant, so the bridge needs no script of its own on the robot, and the socket works next to `ur_rtde` without taking the control connection. |
| An arm stop holds the gripper where it is | Chosen by the maintainer. Opening on a stop drops held objects. A finger move in progress stops, and a grip is kept. |
| Senders can move the gripper; the window always can | Chosen by the maintainer. Sketches can grab things. Sender messages are ignored while the arm is stopped, but the window's buttons still work, so a grip can be released then. |
| The bridge never activates the gripper by itself | Activation moves the fingers fully. It happens only from the window's Activate button or the pendant. |
| Everything people see or write is in centimetres and degrees, in the robot base frame | Chosen by the maintainer. One unit across messages, the window and the config, readable at the scale of a table. `/target` in the base frame matches the pendant. The code stays in metres to match `ur_rtde`, so motion and limit code is unchanged. Replaces 0 to 1 in the box. |
| Looking may turn the tool up to 90° from fingers down | Chosen by the maintainer, so the arm can point sideways at people. It is a separate limit, and the `/target` tilt limit stays 30°. |
| Looking works like a desk lamp: the sender gives only a look point and a distance | Chosen by the maintainer. The whole arm reaches toward what it looks at, which is more expressive than turning a fixed tool, and students send one point. |
| Looking distances are measured from the gripper tip | Chosen by the maintainer. One origin for everything students measure, the TCP, which the box already uses. |
| The look axis is a setting chosen from six tool axes, not part of each message | Students make different objects for the gripper to hold, so the axis that should point depends on the object. Six square axes cover objects gripped square, and the 3D view shows which is which. |
| With an object length set, the box covers the held object too | Chosen by the maintainer. The box limits the gripper tip, so a long object could reach the table with the tip inside the box. |
| Servers run on asyncio, the servo loop on its own thread, sharing one lock | The servo loop needs steady timing that an event loop busy with network traffic cannot promise. One lock keeps message handling and motion steps from interleaving. |
| A paused arm has its own mode, `paused`, shown in amber | After the watchdog stops it, the arm moves again by itself when targets return. Showing that as Idle hid it from whoever stands at the arm. UI text uses two words: Stopped needs Resume, Paused carries on by itself. |
| The bridge announces a large turn when following starts | The tool turns back to its resting angle over a few seconds after freedrive or the pendant left it turned. People at the arm should not be surprised by wrist motion. |
| Start-up warns when wrist 3 is more than 180° from 0° | Turning the tool can wind wrist 3 to its limit within a session or two, which ends in a protective stop. |
| Saving a pose past the `/target` angle limits works, and says so | Poses keep what the hands made. The warning explains why the next `/target` turns the tool back. |
| `/move` will run to its end without the sender watchdog | Chosen by the maintainer. A one-shot move like a pendant MoveL has a known end, as `/pose` does. `/stop`, the window's Stop and the robot-side watchdog still apply. |
| `/move` has no step limit and runs at the approach speed by default | The step limit catches jumps in a stream. A move is one point the student chose, at a known slow speed, drawn in the 3D view while it moves. A speed share up to 1 reaches `max_speed`, the same cap as following. |
| `/pose` takes an optional speed | Speed is a per-move setting on the pendant, and a design material. The default stays the approach speed, and a share of 1 reaches the joint and tool caps, never past them. |
| The window shows the pendant's numbers beside the bridge's | Students arrive from the pendant with millimetres and RX RY RZ. Showing both for the same pose lets them check the frame, units and angles for themselves. |
| The window lists the last messages and what happened to each | The step 2 question is "I sent this, what did the arm do with it?". Counters do not answer it. |
| Try a point goes through the same message path as a sender | It is the bridge's version of jogging, and shows the exact `/move` text a sketch would send. Using `Bridge.handle` means no second set of checks to keep in step. |
| Poses show their coordinates and copy as `/move` | Sketches and agents can use saved points without inventing coordinates. |
| Expert controls sit in a collapsed Instructor section | Every visible control reads as something students are expected to understand. The filter is the bridge's job. |
| Senders get `/workspace` on connect | Sketches map to the box without copying numbers that could go stale. OSC has no connection, so OSC senders ask with `/workspace`. |
| `/move` is refused while a clip plays | A clip moves in joint space. Stopping it, then starting a straight-line move, should be two deliberate steps. |
| Only the window clears a stop made at the window or by the robot | Chosen by the maintainer. A sketch's `/resume` should not undo a Stop someone pressed because something looked wrong. A sender can still clear its own `/stop`. |
| The window resumes through pywebview's `js_api`, not HTTP | Any local program can send the control header and fake an Origin, so an HTTP resume could be called by a student script. The js_api reaches only the native window's page. Stop stays on HTTP, since stopping from anywhere is fine. |
| The window's pendant readout uses RX RY RZ in degrees | Chosen by the maintainer, to match what students copy from the pendant. Messages keep yaw and tilt. |
| Students do not edit the config | Chosen by the maintainer. The resting orientation and box values stay out of the student guide. |
| Docs say "the pendant's Base axes, in centimetres", not "the same numbers" | The pendant shows millimetres. The old wording invited students to type -650 for -65 cm. |
