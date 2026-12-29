# Robotiq gripper control beside Animaquina

How we control a Robotiq 2F-140 on a UR10e beside Animaquina. It changes nothing in Animaquina. Everything here ran on URSim 5.26 with a stand-in gripper (URCap 3.48.0). None of it has run with a real gripper yet.

## What is here

| File | What it is |
| --- | --- |
| [robotiq_urcap.py](robotiq_urcap.py) | Start here. The gripper connection in plain Python, with no Blender and no packages. Run it to open, close or read a gripper |
| [pick_and_place.script](pick_and_place.script) | A URScript program from Animaquina, with our gripper steps added |
| [gripper_drive.py](../station-twin/gripper_drive.py) | Live control in Blender, from a slider or keyframes |
| [gripper_export.py](../station-twin/gripper_export.py) | Adds gripper steps to Animaquina's UR program |
| [ursim_gripper.py](../ursim-kit/ursim_gripper.py) | A stand-in gripper for URSim, to test without hardware |
| [ur10e_station_twin.blend](../../twin/ur10e_station_twin.blend) | Our station in Blender: arm, stand, table, workspace box and moving gripper (10 MB) |

## Live control

The Robotiq URCap listens on the robot controller, port 63352, and takes short lines of text. This connection is separate from the arm's, so the gripper can move while RTDE or a script runs the arm. A web page cannot open this kind of connection itself, so it belongs in whatever part of the app talks to the robot.

    SET POS 255 SPE 81 FOR 67 GTO 1     move, 0 is open and 255 is closed
    GET STA                             3 is activated and ready
    GET OBJ                             0 moving, 1 or 2 stopped on an object, 3 arrived
    GET POS                             where the fingers are

What we ran into:

- The reply to `SET` is `ack` with no line ending. Replies to `GET` have one. Waiting for a line ending after `ack` hangs.
- A move sent before the gripper is activated also gets `ack`. The gripper then makes that move as soon as it is activated. Check `STA` first.
- Right after a move is sent, `OBJ` can still show the last one. Wait until `PRE` matches the position you asked for, then watch `OBJ`.
- `OBJ` is also 0 before the first move after activation. `GET GTO` tells them apart: it is 0 then, and 1 once a move was sent.
- Closed on nothing, `POS` reads about 230, not 255.
- To stop the fingers, read `POS` and send it back as the new position. Do this only while `OBJ` is 0, so a grip on an object is kept.

For live control we send a move only when the value changes, about 25 times a second at most. We start from the measured position, so turning it on moves nothing. When the robot reports a stop (dashboard port 29999, `safetystatus`), we stop the fingers too.

## Gripper steps in an exported program

See [pick_and_place.script](pick_and_place.script). The functions at the top (`gripper_start`, `gripper_move`) can be pasted into any program. After the `movel` to a marked point, the program calls `gripper_move` and waits. The blend radius of that `movel` is 0, so the arm is still while the fingers move. `gripper_start` runs before the first move and stops the program if the gripper is not activated.

## Testing without a gripper

[ursim_gripper.py](../ursim-kit/ursim_gripper.py) runs inside the URSim container, with the Robotiq URCap installed. It opens and closes but never holds anything. Our [URSim kit](../ursim-kit/) sets all of this up, including the URCap.

## The Blender setup

[ur10e_station_twin.blend](../../twin/ur10e_station_twin.blend) is set up for Animaquina 0.1.0 in Blender 5.2. The object `Gripper_Robotiq_2F-140` has a property, `amount`, from 0 (open) to 1 (closed), that moves the fingers. It can be keyframed.

Our Gripper tab is a small Blender extension. To install it from this repository, put these five files in one folder, zip it, and choose Install from Disk in Blender's preferences:

- `__init__.py` and `blender_manifest.toml` from [station-twin/extension](../station-twin/extension/)
- `gripper_live.py`, `gripper_drive.py` and `gripper_export.py` from [station-twin](../station-twin/)

## Puppet Mode on UR

We tested this with the stock `ur_rtde` 1.6.6 on a Mac, not the build Animaquina bundles for Windows. The arm and gripper followed one Blender timeline. With Animaquina's speed at 5 cm/s, the arm reached 20 cm/s following fast keyframes. The `ur_rtde` documentation says `servoL` does not use its speed and acceleration values, so the setting has no effect there.
