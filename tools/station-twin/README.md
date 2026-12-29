# Station twin with a moving gripper

These scripts make `twin/ur10e_station_twin.blend`, the file students download from the site's Animaquina page. It is the station twin with a Robotiq 2F-140 whose fingers open and close. `amount`, a custom property on the gripper's body, sets the opening from 0 (open) to 1 (closed), as in the bridge's messages.

The steps for students are in the guide, steps 11 to 13: opening and closing, keyframes, and showing the real gripper live.

`gripper_live.py` is inside the Blender file. It makes the Gripper tab and follows `/gripper/state` over the bridge's WebSocket. It never sends the bridge a message, so it cannot move the gripper or the arm. Animaquina's own live connection cannot do this, because the gripper's position is not in the robot registers it reads.

The live display has only been tested with the bridge's fake gripper.

## The Gripper tab and the setup script

`extension/` makes `gripper_live.py`, `gripper_drive.py` and `gripper_export.py` into a small Blender extension, so students do not run a script each time they open the file. `scripts/build_site.py` puts them together in the download, as `station_gripper/`.

`twin/setup.sh` and `twin/setup.cmd` find Blender and run `twin/setup_station.py` in it. That downloads Animaquina's 0.1.0 release, checks its SHA-256, installs both add-ons, and opens the station file to check them. On a Mac it leaves out `vendor_py`, the release's drivers for Windows, which gives the same add-on as Animaquina's own build script without them. To move to another release, change `VERSION` and `SHA256` there and test again.

Run on a Mac with the real download, in an empty Blender 5.2.0 profile, on December 27, 2026: it installed in about 5 seconds, a second run was fine, and the gripper program it exported was byte for byte the one run on URSim. The Windows script has not been run on Windows yet.

## Live control of the gripper

`gripper_drive.py` makes the gripper on the robot follow `amount`, from the slider or keyframes. Animaquina has no gripper control for UR arms, but it does not need changing. The gripper has its own connection, the URCap's port 63352, so this works beside Animaquina's connection to the arm. It takes the address from Animaquina's settings. It does not go through the bridge.

- It is off until someone turns it on and confirms. It then sets `amount` to the measured opening, and sends nothing until `amount` changes.
- Speed and force stop at the same caps as in an exported program.
- It asks the robot's dashboard, port 29999, for the safety status five times a second. On a stop, a lost connection, or a gripper that is not ready, it turns off and does not come back by itself. Turning off stops moving fingers and keeps a grip.
- It never activates the gripper.
- The URCap answers a command with `ack` and no line ending. Do not wait for one.
- Do not run it with the bridge. Both would command the gripper.

Run on URSim 5.26 with the kit's stand-in gripper on December 28, 2026, in Blender 5.2.0 on a Mac:

| Case | Result |
| --- | --- |
| Animaquina moving the arm along a path while keyframes play | The arm kept its speed for the whole path. The fingers followed the keyframes |
| Protective stop with the fingers moving | The fingers stopped, control turned off |
| Turned on during a protective stop | Refused, with the reason |
| Blender quit, or another file opened, with the fingers moving | The fingers stopped |

Animaquina's connection used its `urx` driver in that test.

### With Puppet Mode

In Puppet Mode the arm follows Animaquina's target live, so one Blender timeline can move the arm and the gripper. It needs `ur_rtde`, which Animaquina's release bundles for Windows only. On a Mac this was tested with the stock `ur_rtde` 1.6.6 from PyPI, put into the add-on's `vendor_py` folder by hand in a test profile. The setup script does not install it. Animaquina's own Install UR Dependencies button also adds pip to Blender's Python, so it was not used.

Run on URSim 5.26 on December 28, 2026:

| Case | Result |
| --- | --- |
| Pick and place, target and gripper keyframed together | The arm followed, and stood still at each point while the fingers moved |
| Protective stop with both moving | Both stopped. Gripper control turned off |
| The stop released, with Puppet Mode still on | The arm stayed still. Puppet Mode still said it was running, but the arm no longer followed |

**Puppet Mode ignores Animaquina's speed setting.** With 5 cm/s set, the arm reached 20 cm/s following keyframes 12 cm apart in one second. `ur_rtde` documents the speed and acceleration of `servoL` as not used. The arm goes as fast as the target does, up to Animaquina's largest step and the limits in the robot's own safety configuration. After a stop, turn Puppet Mode off before releasing it. What Animaquina's own Windows build of `ur_rtde` does then has not been tested.

To check on an arm, with lab staff: that a real gripper follows a stream of small changes smoothly, that a grip is kept when control is turned off, and that a protective stop stops the fingers.

## Gripper steps in an exported program

`gripper_export.py` asks Animaquina for its normal program, then adds to the text. It changes nothing in the add-on. After the move to each marked point it sends the gripper a command through the URCap's socket on the controller, port 63352, and waits until the fingers arrive or meet an object. It takes the blend off that move, so the arm is at rest. Speed and force stop at the caps in the bridge's example config, and a test keeps the two the same.

The marks are a float on each point, `gripper_amount`: 0 to 1, or below 0 for no step.

Run on URSim 5.26 with the kit's stand-in gripper on December 27, 2026:

| Case | Result |
| --- | --- |
| Pick and place, seven points, three gripper steps | The arm stopped at each marked point, waited for the fingers, and finished |
| Gripper not activated | A message on the pendant. No joint moved |
| Gripper gone while closing | The arm stayed at the point |

To check on an arm, with lab staff: that a real gripper answers the same way, that closing on an object lets the program go on, and that the object is still held during the move after it. The program leaves the payload as the installation has it, so the weight of a held object is not in it. It starts with Animaquina's joint move to the home pose, at the add-on's joint speed.

## How true it is

Measured by `check_gripper.py` against Robotiq's STEP files.

| | Largest difference |
| --- | --- |
| Fingers closed | 0.2 mm |
| Fingers open | 0.5 mm |

Robotiq's open file is itself 0.5 mm out from left to right. It also has one finger's inner arm on back to front, unlike the closed file. The rig follows the closed file there, and is exactly even on both sides.

Each finger is a parallelogram of two 100 mm arms, so the poses in between come from the real hinges and the fingertips never tilt.

The fingers in the file always stay parallel. The real ones can also wrap round an object, which the file does not show.

**The fingertips move out as they close.** The TCP in this file and in the bridge's settings is the centre of the open fingertips, 194 mm from the flange. It does not move with the fingers. Distances past the TCP, along the tool:

| `amount` | Centre of the fingertips | Ends of the fingers |
| --- | --- | --- |
| 0, open | 0 mm | 33 mm |
| 0.5 | 19 mm | 52 mm |
| 1, closed | 24 mm | 56 mm |

## To check on a real gripper

1. **The two ends.** Open and close the gripper fully and read the number in the Gripper panel. Robotiq says 0 and 1, but a gripper may stop a little short of both. If so, put its readings in `READS_OPEN` and `READS_CLOSED` near the top of `gripper_live.py`.
2. **Half way.** Send `amount` 0.5 and measure the gap. The twin shows 70 mm. Robotiq calls the relation "quasi-linear" and gives no formula. If the reading follows the arm's angle instead, the gap is about 74.5 mm.
3. **The travel.** Measure how far the fingertips move out between open and closed. Expect 23 to 24 mm.
4. **The delay** between the real fingers and the ones on screen.

The URSim kit's stand-in gripper follows Robotiq's published numbers, not a real gripper, so none of this can be checked there.

## Rebuilding

Two steps, both with Animaquina installed in Blender 5.2. They need the lab's `3dfiles/` folder, which is not in git.

1. `3dfiles/scripts/build_animaquina_twin.py` rigs the arm and draws the workspace box. It writes `3dfiles/animaquina/ur10e_station_twin_solid_gripper.blend`. Its gripper is one solid mesh, and students do not get this file.
2. `rig_gripper.py` gives it moving fingers and writes the student file. Run it, and the checks, from the repository's top folder.

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup -P tools/station-twin/rig_gripper.py -- 3dfiles twin/ur10e_station_twin.blend
```

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup -P tools/station-twin/check_gripper.py -- 3dfiles twin/ur10e_station_twin.blend
```

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup -P 3dfiles/scripts/check_animaquina_twin.py -- twin/ur10e_station_twin.blend
```

`tests/test_gripper_live.py` runs the live display against the bridge's fake gripper. After editing `gripper_live.py`, rebuild, since the file carries its own copy.

`scripts/build_site.py` zips `twin/` as the download. Nothing else writes the station file there.
