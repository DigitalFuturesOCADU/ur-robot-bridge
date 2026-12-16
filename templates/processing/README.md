# Processing starter

A Processing sketch connected to UR Robot Bridge over OSC, ready for your own motion.

1. Open UR Robot Bridge. Away from the lab it runs a fake robot.
2. In Processing, install the **oscP5** library: Sketch > Import Library > Manage Libraries, search for oscP5, Install.
3. Open `ur_bridge_starter/ur_bridge_starter.pde` and press Run.
4. Press D or click **Drive**, then move the mouse over the window. The orange ring is the target, the green dot is the tool. Space or **Stop** stops the arm, and R clears that stop.

Change `nextTarget()` in the sketch to make your own motion. It returns a point in centimetres, or `null` to pause.

The sketch sends to port 9000 and listens on port 9001. Only one program can listen on 9001 at a time, so close other OSC programs first. To rename the sketch, rename the folder and the `.pde` file together.

`AGENTS.md` tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder.
