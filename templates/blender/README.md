# Blender starter

A Blender script connected to UR Robot Bridge over OSC, ready for your own motion. For Blender 4.2 and later.

1. Open UR Robot Bridge. Away from the lab it runs a fake robot.
2. Open `ur_bridge_starter.py` in Blender's Text Editor and press **Run Script**.
3. In the 3D View, press N and open the **UR Bridge** tab. It says whether it can hear the bridge, and shows the arm's mode, the tool's position and the box.
4. Tick **Drive**. The arm goes slowly to a circle in the middle of the box and follows it.

**Stop** sends `/stop` and turns Drive off.

Change `next_target(t)` in the script to make your own motion. `t` is the seconds since Drive was ticked. It returns `(x, y, z)` in centimetres in the robot's base frame, or `None` to pause. Run the script again after each change.

Blender is Z up and right-handed, like the robot's base frame, so a Blender position in metres times 100 is the robot point in centimetres.

Only one program can listen on port 9001, where the bridge's replies arrive. If the panel says the port is in use, close the other program and run the script again.

`AGENTS.md` tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder with the script.

For playing a whole animation on the robot, see `examples/blender/play-animation` in the bridge's repository.
