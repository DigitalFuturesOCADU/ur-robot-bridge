# Station twin with a moving gripper

These scripts make `twin/ur10e_station_twin.blend`, the file students download from the site's Animaquina page. It is the station twin with a Robotiq 2F-140 whose fingers open and close. `amount`, a custom property on the gripper's body, sets the opening from 0 (open) to 1 (closed), as in the bridge's messages.

The steps for students are in the guide, steps 11 to 13: opening and closing, keyframes, and showing the real gripper live.

`gripper_live.py` is inside the Blender file. It makes the Gripper tab and follows `/gripper/state` over the bridge's WebSocket. It never sends the bridge a message, so it cannot move the gripper or the arm. Animaquina's own live connection cannot do this, because the gripper's position is not in the robot registers it reads.

The live display has only been tested with the bridge's fake gripper.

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
