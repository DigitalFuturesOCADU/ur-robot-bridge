# Station twin with a moving gripper

`ur10e_station_twin.blend` is the station twin with a Robotiq 2F-140 whose fingers open and close. One control sets the opening. It can be dragged, keyframed, or follow the real gripper live through the bridge.

This is not yet the file students download. That one is in `twin/` and has a solid gripper. See "Giving it to students" below.

## Using it

**Open and close the gripper.** Click the gripper's body. In the Properties editor, open the **Object** tab and then **Custom Properties**. Set `amount`, from 0 (open) to 1 (closed). It means the same as `amount` in the bridge's gripper messages. `opening_mm` below it shows the gap between the fingertips.

**Animate it.** Hover over `amount` and press **I** to set a keyframe, as for any other value.

**Show the real gripper live.**

1. Start the bridge on the same computer.
2. In Blender, click the **Scripting** tab at the top. `gripper_live.py` is already open there. Click the **Run Script** triangle above it.
3. Go back to the **Layout** tab. Press **N** over the 3D view and click the **Gripper** tab.
4. Click **Show live**. The fingers follow the real gripper, and the panel says whether it is moving, still or holding an object. **Stop live** hands the slider back.

Run the script again each time you open the file. It needs no add-on, and it works beside another program that is using the bridge.

The live display only reads. It never sends the bridge a message, so it cannot move the gripper or the arm. The arm in the file does not follow the real arm. If `amount` has keyframes, playing the animation and the live display both set it, so use one at a time.

Animaquina's own live connection cannot do this. It reads the robot's registers, and the gripper's position is not in them.

## How true it is

Measured by `check_gripper.py` against Robotiq's STEP files.

| | Largest difference |
| --- | --- |
| Fingers closed | 0.2 mm |
| Fingers open | 0.5 mm |

Robotiq's open file is itself 0.5 mm out from left to right. It also has one finger's inner arm on back to front, unlike the closed file. The rig follows the closed file there, and is exactly even on both sides.

Each finger is a parallelogram of two 100 mm arms, so the poses in between come from the real hinges and the fingertips never tilt.

**The fingertips move out as they close.** From open to closed they travel 23.6 mm further from the robot, along the tool. Most of that is early: 19 mm by half closed. The TCP in this file and in the bridge's settings is the centre of the open fingertips, 194 mm from the flange, and has not been changed. With the gripper closed, the real fingertips reach about 24 mm past it.

## To check on a real gripper

1. **The two ends.** Open and close the gripper fully and read the number in the Gripper panel. Robotiq says 0 and 1, but a gripper may stop a little short of both. If so, put its readings in `READS_OPEN` and `READS_CLOSED` near the top of `gripper_live.py`.
2. **Half way.** Send `amount` 0.5 and measure the gap. The twin shows 70 mm. Robotiq calls the relation "quasi-linear" and gives no formula. If the reading follows the arm's angle instead, the gap is about 74.5 mm.
3. **The travel.** Measure how far the fingertips move out between open and closed. Expect 23 to 24 mm.
4. **The delay** between the real fingers and the ones on screen.

URSim has no gripper, so none of this can be checked there.

## Rebuilding

These need the lab's `3dfiles/` folder, which is not in git, and Animaquina installed in Blender 5.2. `rig_gripper.py` starts from `3dfiles/animaquina/ur10e_station_twin.blend` and does not change it. Run from the repository's top folder, with your own path to `3dfiles`.

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup -P tools/station-twin/rig_gripper.py -- 3dfiles tools/station-twin/ur10e_station_twin.blend
```

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup -P tools/station-twin/check_gripper.py -- 3dfiles tools/station-twin/ur10e_station_twin.blend
```

```bash
/Applications/Blender.app/Contents/MacOS/Blender -b --factory-startup -P 3dfiles/scripts/check_animaquina_twin.py -- tools/station-twin/ur10e_station_twin.blend
```

`tests/test_gripper_live.py` runs the live display against the bridge's fake gripper.

After editing `gripper_live.py`, rebuild, since the file carries its own copy.

## Giving it to students

Copy `ur10e_station_twin.blend` over the one in `twin/`, and add "Using it" above to the Animaquina guide. `scripts/import_animaquina.py` copies the old file from `3dfiles/animaquina/` into `twin/`, so put the new one there too.
