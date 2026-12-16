# three.js starter

A three.js page connected to UR Robot Bridge, ready for your own motion. It draws the working area, the robot's base and axes, the target and the tool in 3D.

1. Open UR Robot Bridge. Away from the lab it runs a fake robot.
2. Serve this folder and open it in a browser. Browsers will not load `main.js` as a module from a file opened from disk, so use a small local server. In this folder:

   ```bash
   python3 -m http.server 8000
   ```

   Then open <http://localhost:8000>. The Live Server extension in VS Code works too.

3. Drag to turn the view, scroll to zoom, right-drag to pan.
4. Tick **Drive**. The tool draws a slow circle in the middle of the box. The orange sphere is the target, the green sphere is the tool. **Stop** or the space bar stops the arm.

Change `nextTarget(t)` in `main.js` to make your own motion. It gets the seconds since Drive was ticked and returns a point in centimetres, `{ x, y, z }`, or `null` to pause.

The page works in the robot's coordinates, with z up. three.js has y up, so `toThree()` and `toRobot()` convert between them. The labelled arrows at the base show robot +x, +y and +z.

`AGENTS.md` tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder.
