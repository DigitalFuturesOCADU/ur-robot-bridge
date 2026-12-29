# One phone drives the robot, in 3D

One person moves the arm by holding a finger on a 3D view of its working area.

1. Put this folder on a web host that phones can open, such as GitHub Pages.
2. Open UR Robot Bridge. Away from the lab it runs a fake robot. In **Phones**, paste your page's address, press **Set**, then **Let phones in**.
3. Scan the code with a phone and tap to join. Hold a finger on the screen, and the arm follows.

To try it on one laptop first, serve the folder there, for example with VS Code's Live Server, and set that address. Then **Copy link** opens it in a browser, and the mouse acts as a finger. The p5.js editor does not work for this, because its pages do not pass the room on to the sketch.

Lifting the finger pauses the arm. **Stop** on any phone stops it, and it is cleared in the bridge's window.

## Make it yours

- Change `nextTarget()` in `main.js` to make your own motion. It gets the finger's place in pixels, and returns a point in centimetres, or `null` to pause.
- Add your own objects to `scene`, from `scene.js`. One three.js unit is 1 cm, and `toThree()` turns a robot point into a three.js position.
- Leave `phone-robot.js` as it is. It joins the robot, and draws the bar and the Stop button. `AGENTS.md` lists its functions.

`AGENTS.md` also tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder.
