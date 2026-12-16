# Teaching path review

A review of ur-robot-bridge against the way the course teaches the arm, written in December 2026 from the code at commit `856ca5d`. It reads the code, the docs and the research reports, and runs the unit tests (226 passed). Nothing here was run against URSim or a robot. Pendant details marked **(to check)** come from PolyScope 5 as generally documented and should be confirmed on the lab pendants.

The course teaches in three steps.

1. **By hand on the pendant.** Jog, freedrive, and save waypoints with a position and an orientation.
2. **Sent over the network.** Send a point and an orientation to the arm live from a laptop, through the bridge, instead of setting it by hand.
3. **Over time, from other programs.** Points generated over time by p5.js, TouchDesigner, Unity, sensors and phones.

The test applied throughout is how directly a student's model from step 1 carries into steps 2 and 3, and whether each new concept earns its place.

## 1. Summary

The bridge is a strong step 3 tool and has no step 2. Its one way to move the arm to a point is `/target`, a streamed setpoint guarded by a 250 ms watchdog. A student who does the obvious step 2 thing, sending one point the way a pendant waypoint is one point, sees the arm move about 1.6 cm and stop. Sending the same point 30 times a second gets there. So the first network lesson today is "stream, or the arm pauses", which is a step 3 idea, and every step 3 concept (watchdog, step limit, approach, filter, modes) arrives at once.

The frame carries over well. Positions are in the robot base frame, measured at the TCP, with the TCP checked against the pendant on connect. That is exactly the step 1 model. Three things break the carry-over. The pendant shows millimetres while the bridge says "the same numbers the pendant shows" in centimetres. The pendant shows orientation as RX RY RZ (or RPY), while the bridge uses yaw and tilt from a resting orientation and never shows the two side by side. And poses, the bridge's nearest thing to waypoints, are saved and played from the window with no coordinates shown.

Stopping and limits are in good shape and should stay as they are. One behaviour needs a decision. Any sender can clear a stop that the person at the window pressed, by sending `/resume`.

The most useful changes are small. Add one message that moves to a point and stops there, like a MoveL. Make the window show pendant units and orientation next to the bridge's own, plus a log of what arrived. Write a one-page student guide. Defer `/look` until after the joint-space check and after students have the step 2 message.

## 2. Concepts a student needs at each step

### Step 1, on the pendant (the starting model)

Base frame and the Base feature on the Move screen. TCP. Jogging. Freedrive. Waypoint (position and orientation). X Y Z in mm. Orientation as a rotation vector or RPY **(to check which the lab pendants show)**. MoveJ and MoveL. Speed and acceleration per move, and the speed slider. Run and stop a program. Emergency stop and protective stop.

### Step 2 today

Everything a student must learn to make the arm go to one point from a laptop.

| Concept | Carries from step 1? |
|---|---|
| Centimetres, where the pendant shows millimetres | Partly. Same axes, factor of 10 |
| Base frame and TCP | Yes |
| Workspace box and clamping | New |
| `/target x y z`, then yaw or yaw tilt_x tilt_y in degrees | New orientation model |
| Resting orientation (axis-angle in the config) | New |
| OSC or WebSocket, ports, the JSON `address` and `args` shape | New |
| Stream at a steady rate or the arm pauses (watchdog, 250 ms) | New, and contrary to waypoints |
| Step limit of 5 cm and rejected jumps | New |
| Slow approach to a far first target, "hold still until Following" | New |
| Modes: idle, approach, follow, clip, record, stopped | New |
| Three kinds of halt: stopped (needs Resume), paused (watchdog), clip stopped | New |
| `/state` and `/status` replies | New |
| Filter (One Euro) | New |
| Poses and clips, recorded from the window | Partly. Poses are waypoints by another name |
| Gripper amount 0 to 1 | Partly. The Robotiq URCap uses percent |

That is about fifteen concepts before the first point is reached, most of them about streaming.

### Proposed smaller list

**Step 2** (eight concepts):

1. The same base frame and TCP as the pendant, in centimetres (pendant millimetres divided by 10).
2. The workspace box. Points outside it are held at its faces.
3. One message, `/move x y z`, that goes to a point and stops there, like a MoveL.
4. Optional yaw, and tilt, in degrees from fingers down. The window shows what the pendant would show for the same pose.
5. Replies. `/status` says Moving, Arrived, or why not.
6. Stop and Resume at the window, and the emergency stop.
7. Poses, which are waypoints saved in the window, and `/pose name`, which goes there like a MoveJ.
8. OSC or WebSocket, taught through one example per tool, not as a protocol.

**Step 3** adds (seven concepts):

1. `/target`, streamed at a steady rate, for live following.
2. Pausing when targets stop, and carrying on when they come back.
3. The step limit. A sudden jump is refused, and the arm stops, then approaches slowly.
4. Approach, then following.
5. `/state` streamed back, for closing the loop.
6. Clips, recorded by hand or from targets, and played by name.
7. The gripper.

Students do not need filter tuning, the servo loop rate and late ticks, the "ignored" counter, OSC out port details, or the config's resting orientation, unless they ask.

## 3. Findings, ranked

Ranked by how much each matters for students and for safe operation together.

### F1. There is no step 2 message. One `/target` barely moves the arm

**Evidence.** `modes/follow.py:115` feeds the watchdog only when a target arrives, and `modes/follow.py:122-125` stops the arm when it has not been fed for `watchdog_ms` (250, `config/arm-a.example.toml:29`). Run on the fake driver from a TCP at (0, -65, 40) cm:

| Sent | Where the tool ended | Mode after |
|---|---|---|
| One `/target 3 -65 40` | x = 1.56 cm | idle, "No targets for the watchdog timeout" |
| One `/target 20 -65 40` | x = 1.00 cm | idle, same |
| `/target 20 -65 40` at 30 Hz for 6 s | x = 20.00 cm | follow |

The same root cause hits step 3 programs that generate points slowly. A generator that emits a new point every second moves the arm for 250 ms after each one, then pauses, so the arm hops about a centimetre at a time. A generator that jumps more than 5 cm between points is refused (`limits.py:85-92`), pauses, then approaches at 5 cm/s.

**Why it matters.** Step 2 is "send a point instead of setting it by hand". On the pendant a waypoint is reached by one move that ends. The bridge has no equivalent for a typed point, so the first thing students learn about network control is a failure mode. Students also cannot try a single point from a terminal or a one-line OSC tool, which is the natural first test.

**Recommendation.** Add `/move x y z [yaw [tilt_x tilt_y]] [speed]`, a one-shot move that goes to a point and stops there.

- It runs through the same `MotionProfile`, the box, and `MotionGate.servo_to`, like follow mode. No new path to the driver (hard rule 3). Add tests for it as a new motion message.
- Default speed is the approach speed (5 cm/s), with an optional speed from above 0 to 1 of `max_speed`, the same 0 to 1 convention as `/clip/play`. Nothing is loosened.
- A new `/move` replaces the current goal. A `/target` takes over from it, and a `/move` ends following.
- It does not use the sender watchdog, because the move has a known end. This changes the rule that motion stops when messages stop, so it needs the maintainer's decision (open question 1). The robot-side watchdog still covers a frozen bridge, `/stop` and the window Stop still win, and the planned straight line can be drawn in the 3D view before and while it moves, as clip paths are now.
- Reply `Moving to [x, y, z] cm`, then `Arrived` or the reason it stopped, so students get the acknowledgement that UR's interpreter mode gives per statement.

`/pose` already behaves like this for saved poses (a planned joint move with no sender watchdog, `bridge.py:131-132`), so the idea is not new to the bridge.

### F2. Any sender can clear a stop pressed at the window

**Evidence.** `bridge.py:123-124` handles a sender's `/resume` and `servers.py:199-201` handles the window's Resume button. Both call the same `_resume` (`bridge.py:251-256`), which clears whatever latched. SPEC section 4 says explicit stops latch "until `/resume` or the window's Resume button". The p5.js example maps the R key to `/resume` (`examples/p5js/follow-mouse/sketch.js:73`). A protective stop must be cleared on the pendant first (`tests/test_bridge.py:84-90`), but once it is, a sender can clear the bridge's latch too.

**Why it matters.** The person at the laptop presses Stop because something looks wrong. A sketch that sends `/resume` on connect, on a key, or in a loop (an easy thing for a student or a coding agent to write "to make sure it runs") undoes that without anyone at the window agreeing. The same applies to stops from the gate itself, which SPEC section 4 calls a bug.

**Recommendation.** Keep the latch, and remember who stopped it. A stop from `/stop` can be cleared by `/resume`. A stop from the window, Space or Escape, a protective stop, a lost connection, an internal error or a gate refusal can only be cleared by the window's Resume button. The sender gets `/status Stopped at the window. Resume there.` This tightens behaviour and needs one test per stop source. Change the example's comment so R is described as clearing the sketch's own stop.

### F3. The pendant shows millimetres. The docs say "the same numbers"

**Evidence.** `README.md:60` says positions are "the same numbers the pendant shows". SPEC section 4c (line 143) says "the same coordinates the pendant shows", and `sketch.js:8-9` repeats "the same numbers the pendant shows". PolyScope's Move screen shows X Y Z in millimetres **(to check the unit setting on the lab pendants)**. The README's own URSim note asks for the TCP as "Z = 194 mm" (`README.md:76`) while the config holds 19.4 cm. The Move screen also shows the tool relative to a chosen feature (Base, Tool, View, or a user plane). Only Base matches the bridge.

**Why it matters.** A student reads X -650.00 on the pendant and types `/target -650 ...`. The bridge clamps it to the box face, which looks like the bridge ignoring them. The axes and origin carry over perfectly, so this is a wording problem as much as a unit problem.

**Recommendation.** Keep centimetres, which the maintainer chose (DECISIONS). Change the wording everywhere to "the same axes and origin as the pendant's Base view, in centimetres, where the pendant shows millimetres". Show a second readout line in the window in pendant terms, `Pendant (Base): X -650.0 Y ... mm`. Put "Feature: Base" on the setup card. When a target is clamped by more than 10 times the box size, add a hint to the status text: "Was this in millimetres? The bridge uses centimetres."

### F4. Orientation on the pendant and in the bridge never meet

**Evidence.** `/target` angles are yaw about base z, then tilt about base y and x, applied to `tool.orientation` (`rotation.py:76-80`, `messages.py:93-97`). The window shows `yaw tilt_x, tilt_y` (`web/app.js:269-273`). The pendant shows RX RY RZ as a rotation vector, or RPY, in radians or degrees **(to check)**. Nothing shows both. Three related surprises follow.

- The first target with no angles turns the tool back to the resting orientation over several seconds, whatever the pendant or freedrive left (`follow.py:113`, `follow.py:160-166`, DECISIONS row on turning under caps).
- A pose saved by freedrive can hold a tilt beyond the 30° `/target` limit, since pose checks cover the box and joints but not the tilt range (`modes/clips.py:154`, SPEC 4a). The next `/target` then turns it back.
- Wrist 3 can wind toward its limit across sessions (SPEC section 10, last item).

**Why it matters.** Yaw and tilt are the right choice for students. A rotation vector near fingers-down flips sign and changes all three numbers for a small turn, which is hard to reason about (DECISIONS row on tool angles). But students arrive from step 1 with RX RY RZ in their heads and pendant screenshots in their notes, and nothing tells them how the two relate. The orientation snap-back is visible wrist motion that someone at the arm may not expect.

**Recommendation.**
- Keep yaw and tilt in messages.
- In the window, show the tool's orientation both ways, `yaw 30° tilt 0°, 10°` and `Pendant RX RY RZ: ...` in the unit the lab pendants use.
- In the student guide, show three photos of the gripper with their yaw and tilt values and their pendant values.
- Before following starts, if the tool is more than 15° from the resting orientation, say so in the status text: "The tool will turn back to fingers down first".
- Build the start-up warning SPEC section 10 suggests for wrist 3 far from 0°.

### F5. Pausing looks the same as idle, and there are three words for halting

**Evidence.** A watchdog stop puts follow mode back to `idle` (`follow.py:122-125`). The window then shows "Idle, waiting for targets" and "Send /target messages to move the arm." (`bridge.py:551-555`, `web/app.js:215`), the same as before anything was sent. Senders get `/status Paused: No targets for the watchdog timeout` (`bridge.py:525-526`). Halting has three meanings: Stopped (latched, needs Resume), Paused (carries on with the next target), and clip stopped (holds, no latch, `bridge.py:125-128`).

**Why it matters.** The arm will move again on its own when the next target arrives, at full speed if that target is within 5 cm of the tool. Someone standing at the arm should be able to see that it is armed and waiting, not idle. Students also need to know which halt needs a person.

**Recommendation.** Give the paused state its own mode and window text: "Paused. Targets stopped. The arm moves again when they come back." Use the amber "busy" style, not the plain idle style. Use two words in all UI text and docs. "Stopped" needs Resume. "Paused" carries on by itself. Report `/clip/stop` as "Clip paused at ..." or fold it into Paused.

### F6. The window shows what the arm does, not what students sent

**Evidence.** The Messages card shows counters only (`web/index.html:86-98`). The target readout hides after 5 s (`web/app.js:287`). The clip table shows name, kind and length, and a pose has no coordinates (`web/app.js:141`). The window cannot send a point.

**Why it matters.** The step 2 question is "I sent this, what did the arm do with it?" A counter of accepted and clamped targets does not answer it. Research on novices checking robot code found a second representation helped only when changes were visible (Cocobo, in `coding-agent-workflows.md`). Poses without numbers cannot be copied into a sketch, which the starter setups draft wanted ("Sketches and agents read them and do not invent coordinates").

**Recommendation.**
- Add a "Last messages" list of the last 10 received, each with its address, its args as sent, and what happened (moved, clamped to ..., refused: jump of 12 cm, ignored while stopped).
- Show each pose's x y z in cm and its yaw and tilt in the clip table, with a "Copy as /move" button that copies the message text.
- Add a small "Try a point" form (x, y, z, yaw) in the window that sends `/move` once F1 exists, and shows the message text it sent. This is the bridge's version of jogging on the pendant, and it shows students the exact message before they write code.

### F7. Students have nothing to read, and the README claims touch events

**Evidence.** `README.md` is for developers (uv, pytest, URSim). The message reference is SPEC section 5, marked "Draft. Names and ranges are placeholders". `README.md:15` lists "Touch events" under "What it does", and SPEC lists `touch.py` (line 44) and `/touch` (line 165), but there is no `touch.py` and nothing sends `/touch` (`messages.py:174` defines the message only). `coding-agent-workflows.md:111` still proposes telling agents the units are "radians, metres, seconds".

**Why it matters.** A student going from the pendant to a first sketch needs about a page, and today has to assemble it from README paragraphs and a draft spec. A feature listed as working that is not there costs a session of debugging.

**Recommendation.** Write `docs/STUDENT_GUIDE.md`, one page, in this order:
1. From the pendant to the bridge. Same Base frame and TCP, cm not mm, yaw and tilt with photos.
2. Start the bridge against the fake robot, read the window.
3. Send one point (`/move`) from the window, then from a sketch.
4. Stream points (`/target`), pausing, jumps, approach.
5. Poses and clips.
6. Stopping, and what the bridge is not.

Add a short message card (one table, final names). Move touch events in the README to "Planned". Update the agent-template line to centimetres and degrees.

### F8. Speed is not something students can choose

**Evidence.** Follow mode always runs toward `max_speed` (25 cm/s) and approach at 5 cm/s (`follow.py:126`). Clips take a speed fraction and the gripper takes speed and force fractions, but `/target` and `/pose` take none (`messages.py:87-101`). Whether the pendant's speed slider scales `servoL` and `servoJ` from `ur_rtde` is not known.

**Why it matters.** On the pendant speed is a per-move setting and the slider is the first thing students reach for. Speed is also a design material. Dragan's legible versus predictable motion and the dance studies in `control-and-simulation-tools.md` treat timing as expressive. PolyScope's default MoveL speed is 250 mm/s **(to check)**, the same as the bridge's 25 cm/s cap, which is a useful anchor to teach.

**Recommendation.** Give `/move` and `/pose` an optional speed from above 0 to 1 of their caps, like `/clip/play`. Do not add speed to `/target`, where the sender's own motion sets the speed. Test whether the pendant speed slider slows the bridge on the arm (open question 4). If it does, teach it as the step 1 control that still works.

### F9. `/look` is a step 3 behaviour with a large concept load

**Evidence.** SPEC section 4b adds a tool frame with three axes, a look axis chosen from six, a look distance, an optional roll, an object length, a shoulder line, and a new 90° turn limit (`limits.max_look_turn`). The look point may lie outside the box, and the tool goes to the box face toward it. SPEC already says the joint-space check comes first.

**Why it matters.** None of these concepts exists on the pendant, so `/look` does not shorten the path from step 1. It is a good expressive primitive for step 3, where students map a tracked person or object to the arm. It also points the tool sideways, up to 90° from fingers down, and reaches toward whatever it looks at. If the look point is a person beyond the table, the tool stops at the box face nearest that person and points at them.

**Recommendation.** Defer `/look` until the joint-space check on follow setpoints is built and `/move` exists. Teach it after `/target`, as the first "behaviour" message. When it is built, keep the box face nearest where people stand well back from the table edge, show the look point and look line in the 3D view, and test the 90° turn at the box corners in URSim before any hardware run. The 90° limit was chosen by the maintainer and is not reopened here.

### F10. Expert controls sit next to student controls

**Evidence.** The Filter card ("Smoothing when slow", "Speed response", a TOML block, `web/index.html:100-110`), servo loop rate and late ticks (`web/index.html:155`), and the Ignored and Errors counters share the main grid with Stop, the 3D view and Clips.

**Why it matters.** Every visible control reads as something students are expected to understand. The filter is the bridge's job, as in Manus and the bridge recommendation in `control-and-simulation-tools.md`.

**Recommendation.** Move Filter, Servo loop, Ignored, Errors and the OSC out port into a collapsed "Instructor" section. Keep Stop, Resume, the 3D view, the readouts, Last messages, Gripper, Poses and clips, and Connections (WebSocket URL and OSC in) on top.

### F11. Poses are waypoints, but nothing says so

**Evidence.** A pose is a clip with one sample, reached by a slow joint move (SPEC 4a, `bridge.py:131-132`), which is how a MoveJ to a waypoint behaves. A new `/pose` or `/clip/play` cancels the one in progress (`bridge.py:172-173`). There is no sequence. Poses can only be saved where the arm is now, from the window (`bridge.py:215-224`). Whether a student can jog with the pendant while the bridge holds the control connection, and then press Save pose, is not tested.

**Why it matters.** "Waypoint" is the word students bring. A sequence of waypoints is the shape of their first pendant program, and they will try to reproduce it by sending `/pose a`, `/pose b`, `/pose c` in a row, which plays only `c`.

**Recommendation.** In the window and the guide, say "Pose (a saved waypoint)". In the guide, show a sequence as sending the next `/pose` after `At pose: "a"` arrives, in a 10-line example. Do not add a queue to the bridge. Test pendant jogging with the bridge connected (open question 5). If it works, teach "jog on the pendant, Save pose in the window" as the literal step 1 to step 2 move.

### F12. Step 3 tools beyond the laptop cannot connect yet

**Evidence.** `config.py:350` refuses any bind but localhost. SPEC section 5 (line 170) defers other devices. The example hard-codes the box (`sketch.js:17-18`). Senders for TouchDesigner, Unity, phone tilt and ESP32 are milestone 8.

**Why it matters.** Phones and sensors are named in step 3. Until the bind opt-in exists, they need a relay on the driving laptop.

**Recommendation.** Keep localhost as the default (DECISIONS). For this term, ship a phone page served by the bridge itself (same origin, so no new bind), or document a relay sketch. Send the box to each sender on connect (`/workspace min max` in cm), so sketches map to the box without copying numbers.

### F13. Small naming and shape issues

- `/state` puts mode and busy between position and angles (`messages.py:158-167`), so readers must skip two fields to reach yaw. Leave it, since senders depend on it, and document it with names.
- Gripper amount is 0 to 1 in messages and percent in the window (`web/app.js:71`) and in the Robotiq URCap. Accept it. Say "0.4 means 40% closed" in the guide.
- The window's box readout ends with "Send /target x y z in cm." (`web/app.js:284`). Once `/move` exists, point to `/move` first.

## 4. Cut, hide, defer, add

**Cut or correct now**
- "The same numbers the pendant shows" in README, SPEC 4c, the example and the config comment (F3).
- Touch events in the README's "What it does" (F7).
- "Idle" as the label for a paused arm (F5).

**Hide from students**
- Filter tuning, servo loop, late ticks, ignored and error counters, OSC out (F10).
- The config's resting orientation as axis-angle. Students never need to type it.

**Defer**
- `/look`, until the joint-space check and `/move` exist (F9).
- `/aim` and `/orbit` from SPEC 4b, until students ask.
- A bind opt-in for other devices, in favour of a same-origin phone page (F12).

**Add**
- `/move`, a one-shot move with an optional speed fraction and an Arrived reply (F1, F8).
- Resume only where the stop came from, for window and robot stops (F2).
- Pendant-unit and pendant-orientation readouts (F3, F4).
- A Paused mode (F5).
- Last messages, pose coordinates with "Copy as /move", and a "Try a point" form (F6).
- `docs/STUDENT_GUIDE.md` and a one-table message card (F7).
- A warning before the tool turns back to fingers down, and the wrist 3 start-up check (F4).
- `/workspace` sent on connect (F12).
- Two more examples. "Send one point" (buttons or typed numbers to `/move`), and "Slow generator" (a point every two seconds with `/move`), before the streaming example.

None of these raises a speed, acceleration, box, step or watchdog value. `/move` without the sender watchdog is the one change to how stopping works, and it is listed as a decision.

## 5. Lessons from other tools

From `docs/research/control-and-simulation-tools.md` and `docs/research/coding-agent-workflows.md`, unless marked.

- **Pendant waypoints first.** A CMU course put PolyScope waypoint programming before URScript and streaming ([CMU 60-428 notes](https://courses.ideate.cmu.edu/60-428/s2018/ref/text/resrc/UR5-technical.html)). This matches step 1 and argues for making the bridge's first message look like a waypoint move.
- **One message, one move, is the classic first remote step.** UR's socket tutorial sends one `movej` or `movel` line and the arm moves ([UR socket tutorial](https://docs.universal-robots.com/tutorials/urscript-tutorials/socket-communication.html)). Interpreter mode adds a reply per statement ([URScript manual, interpreter mode](https://www.universal-robots.com/manuals/EN/HTML/SW5_26/Content/prod-scriptmanual/all_scripts/InterpreterMode.htm)). Borrow both for `/move` and its Arrived reply (F1). Avoid what the forum reports for sending a new program per target, half-second stops between moves ([UR forum](https://forum.universal-robots.com/t/realtime-control/9495/4)). The bridge avoids that by keeping one servo stream.
- **Stop sending when the person leaves.** Quipt stopped commanding the arm when the person left the work zone ([Quipt](https://madeline-gannon.squarespace.com/quipt)). That is the bridge's watchdog, and it is worth teaching as a behaviour students design with, not a fault (F5).
- **Filter in the bridge.** Manus filtered tracked points with a One Euro filter and easing ([Creative Applications](https://www.creativeapplications.net/project/manus-exploring-pack-behaviours-in-autonomous-robots/)). The bridge does the same, so its knobs can be hidden (F10).
- **Body, then controller, then timeline.** A 2026 workshop with 21 students recommends performing a movement with the body, exploring it with a hands-on controller, then refining it on a timeline ([Zibetti et al.](https://arxiv.org/html/2602.04137v1)). This is close to the course's three steps. The "controller" moment suggests the window's "Try a point" form and a gamepad or phone sender early in step 3.
- **Record by hand, replay exactly.** Breathless recorded teach-mode motion and replayed it, built motifs from joint sinusoids, and used a 20 N push as a cue ([Breathless](https://arxiv.org/html/2411.12361v2)). Dancers used exact repetition as a base for improvisation ([Chang et al.](https://arxiv.org/html/2505.23090v1)). Clips and poses already serve this. The push cue needs touch events, which are not built (F7).
- **A design-school bridge with remote freedrive.** Kilian's UR3 Bridge at KISD takes OSC or MQTT and ships a Max patch with remote freedrive and a follow demo ([ur3-bridge](https://github.com/jakobkilian/ur3-bridge)). It is precedent for keeping the bridge thin and putting examples first. It targets a UR3, so its settings do not transfer.
- **Legible motion.** Dragan's distinction between predictable and legible motion makes speed and path a design choice ([Dragan et al.](https://publications.ri.cmu.edu/legibility-and-predictability-of-robot-motion)), which supports a speed fraction on `/move` and `/pose` (F8).
- **Mapping needs tuning.** A webcam hand-control pipeline for a UR5 found scaling needs hand tuning, because the arm is longer than a human arm ([Banks](https://brevinbanks.github.io/UR5VisualHandControl.html)). Sending the box on connect lets examples map to it without copied numbers (F12).
- **Second representations, with visible change.** Novices checked robot logic better with a second representation only when changes between versions were visible ([Cocobo](https://arxiv.org/html/2407.20712v1)). External critics on a simulated trace beat rules in a prompt ([RoboCritics, arXiv 2603.06842](https://arxiv.org/pdf/2603.06842)). The 3D view and the gate already play these roles. A message log makes the link from what was sent to what moved (F6).
- **State the move before it happens.** RoboDK's real-robot agent skill makes the agent state the robot, motion and speed and ask for a go-ahead for each move ([RoboDK Agent Skills](https://github.com/RoboDK/RoboDK-Agent-Skills)). For the bridge, the planned `/move` path in the 3D view and the "Moving to" reply do the stating, and the person at the window keeps the Stop (F2).
- **A vocabulary of named poses and clips.** In every LLM and robot art case found, the model chose among motions people made ([Bossema et al.](https://arxiv.org/html/2506.18711v1)). The starter setups draft proposed a named poses file that sketches and agents read instead of inventing coordinates (`starter-setups.html`, shared foundation). Showing pose coordinates and making them copyable serves students and agents alike (F6, F11).
- **Pre-lab reading.** UR Academy's free e-learning (about 8 hours) works as a pre-lab, and a studio reports design students writing programs within hours after it ([UR blog on AATB](https://universal-robots.com/blog/counter-productive-robotics-artists-use-ur10-robot-to-accomplish-the-impossible)). Step 1 can lean on it, leaving the student guide to cover only the bridge.

Something to avoid, from the same reports. Unity's free robotics packages and several UR bridges (Machina, ofxRobotArm) went stale within a couple of years. The bridge stays maintainable by staying small, which argues against adding `/aim`, `/orbit`, queues or full orientation input before students ask.

## 6. Open questions for the maintainer

1. **`/move` without the sender watchdog.** Should a one-shot move run to its end after the sender goes quiet, as `/pose` does, with the robot-side watchdog, `/stop` and the window Stop still in force? Or should it need the sender to keep the connection open?
2. **Resume after a window stop.** Should only the window clear a stop pressed at the window, or by the robot (F2)? This changes SPEC section 4's "until `/resume` or the window's Resume button".
3. **Centimetres or millimetres.** Centimetres were chosen. Given the pendant shows millimetres, is a second pendant-unit readout enough, or should messages accept millimetres too?
4. **Pendant speed slider.** Does it scale `servoL` and `servoJ` from `ur_rtde` on PolyScope 5.26? **(to test on the arm)**
5. **Pendant jogging with the bridge connected.** Can students jog from the Move screen while `ur_rtde` holds the control connection, then Save pose in the window, or does jogging end the control script? **(to test in URSim, then on the arm)**
6. **Which orientation view do the lab pendants use**, rotation vector or RPY, radians or degrees? The window's second readout should match it.
7. **`/look` this term?** If yes, after the joint-space check and `/move`, and taught after `/target`.
8. **Poses beyond the `/target` tilt range.** Should Save pose warn when the tool is tilted beyond `max_tilt`, since the next `/target` will turn it back?
9. **Touch events.** Build them this term (hardware only, per CLAUDE.md), or list them as planned?
10. **Phones and sensors.** A same-origin phone page served by the bridge, a relay sketch, or the bind opt-in?
11. **Config edits.** SPEC section 7 leaves it to course policy whether students may edit the config. The answer decides whether the resting orientation and the box belong in the student guide at all.
