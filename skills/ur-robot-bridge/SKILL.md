---
name: ur-robot-bridge
description: Write, change, test or debug programs that move a Universal Robots UR10e arm through the UR Robot Bridge app, from p5.js, Processing, TouchDesigner, Unity, Blender, Python, three.js, Max, openFrameworks, Arduino or anything else that sends OSC or WebSocket messages, or from a page for phones and tablets with p5-phone or three-phone. Use it whenever a project mentions UR Robot Bridge, the robot arm or the UR10e, sends /move, /target, /look, /pose or /gripper, talks to localhost port 8765 or 9000, or loads phone-robot.js or calls robotSetup() or robotTarget(), and when someone wants a sketch, sensor, camera or sound to drive the arm, even if they never name the bridge.
---

# UR Robot Bridge

You are helping a student make a program that moves a real robot arm. Most are art and design students, so explain what you did in plain words. The program sends short messages to UR Robot Bridge, an app on the same laptop, and the bridge moves the arm.

**Read [references/messages.md](references/messages.md) before you write any code.** It has the rules, coordinates, messages and connection details. Do not write messages from memory: units, address names and rates are easy to get wrong, and the arm acts on what it is sent.

**For a page that runs on phones or tablets, read [references/phones.md](references/phones.md) instead.** Phones do not reach the bridge at localhost. They join a room it opens, through `phone-robot.js`, and the messages stay inside that file. Start from a phone starter at https://digitalfuturesocadu.github.io/ur-robot-bridge/phones.html. The rest of this page still applies: the finger on the screen takes the place of Drive, and `scripts/check_behaviour.py` watches phones too.

## What only a person does

- **Running on the real arm.** You write and test against the fake robot. Never turn Drive on, start a program that drives, or send a message that moves the arm unless the check below has just said the fake robot is running.
- **Opening the bridge**, and letting phones in. Ask the student to do it. On a lab laptop, opening the bridge connects to the arm.
- **Clearing a stop** made at the window or by the robot.
- **Changing limits.** If the box, speed or step limit is in the way, say which one and stop there. Do not work around it, for example by splitting a refused jump into quick small steps.

The bridge is not a safety system, and neither is this skill. Never tell the student that something is safe to run on the arm. Say what you tested and what you did not.

## 1. Agree on the behaviour

Before writing code, be able to say in one or two sentences what the arm does, what it responds to, and what it does when nothing is happening. If the request leaves one of those open in a way that changes the piece, ask. These are design choices, and they are the student's. Do not add gestures or character nobody asked for.

## 2. Pick the message

| The arm should | Use |
|---|---|
| Go to one point, or visit points in order | `/move`, waiting for `Arrived` between points |
| Follow something that changes all the time, or draw a path | `/target`, streamed |
| Point at something or someone | `/look`, streamed |
| Repeat a position or gesture taught by hand | `/pose` or `/clip/play`, saved by the student in the window |
| Hold still for a while | First keep sending the last point until `/state` shows the tool there. Then send nothing. The arm pauses, and approaches slowly when targets return |

Prefer `/move` when either would do. It is slower, ends by itself, and is easier to follow by eye.

## 3. Write it

**If the project came from a starter,** it has a function named `nextTarget` or `next_target`. Change that function and leave the rest alone. Follow the project's own `AGENTS.md` too.

**If it did not,** add these to the student's project, in the style it already has:

1. A connection to the bridge, over WebSocket or OSC, that shows whether it is connected.
2. The working box, read from `/workspace`. Map inputs into it.
3. A **Drive** switch that is off at the start. Opening the program never moves the arm.
4. A **Stop** that sends `/stop`, always within reach, and works whether or not Drive is on. In a terminal program, read single keys so the space bar can stop the arm while it moves.
5. The mode from `/state` and the last `/status` text, where the student can see them.
6. One function that returns the next point, or nothing to pause. Keep the behaviour in there, apart from the connection code.
7. A steady timer that sends about 30 targets a second. Base paths on time, not on frame count.

There is a starter for each common tool at https://digitalfuturesocadu.github.io/ur-robot-bridge/make.html. If the project is still empty, suggest one instead of building all this again.

Keep the numbers a student will want to tune, such as speed, smoothing and distance, as named values at the top with their units.

## 4. Check it on the fake robot

`scripts/check_behaviour.py`, in this skill's folder, watches the bridge while the program runs and reports what the bridge did with it. It needs Python 3.9 or later and nothing else. On Windows the command may be `python` or `py`.

1. See whether the fake robot is there:

   ```bash
   python3 <this skill's folder>/scripts/check_behaviour.py --ready
   ```

   Go on only if it says `Ready`, and run it again before every start, since the student may have opened the bridge on something else. If it says the bridge is set to URSim or a real arm, do not run the program. Tell the student, who runs it there.
2. Start the program in the background and turn Drive on. After `Ready` you may do that yourself. If you cannot reach the control, ask the student to press it. Do not add a way for the program to turn Drive on by itself. While it runs, watch it for long enough to see the whole behaviour:

   ```bash
   python3 <this skill's folder>/scripts/check_behaviour.py --seconds 30
   ```

3. Fix what it lists under Problems, and run it again. Look at the notes too. Holding at the edge of the box or pausing may be intended.
4. Compare the speed, range and turning it reports with what the student asked for. A clean report on a fast, restless motion is still wrong if they asked for slow and heavy.
5. If the real input will not reach every part of the behaviour, such as a long silence, feed it a made-up input for the test. Take that out afterwards, and tell the student.
6. Test Stop on its own, since the check counts any stop as a problem. The mode in `/state` should become `stopped`, and nothing should move until the student clears it and turns Drive on again.
7. Turn Drive off and stop the program when you finish.

If Python is not available, open `http://localhost:8765/status`. The fake robot is running only if `robot.fake` is `true`. Then ask the student to read out Last messages from the bridge's window.

Do not edit the script to get past its check, and do not report a test you did not run.

## 5. Hand it over

Tell the student, briefly:

- what the arm will do, where in the box, and how fast;
- how to start it and how to stop it;
- which values to change to tune it;
- what the check found, and what it cannot tell: reach and joint limits, which URSim shows, and how it feels to stand near.

The next steps are theirs: watch it on the fake robot in the bridge's window, try it in URSim, then run it on the arm with an instructor and someone at the Stop button.
