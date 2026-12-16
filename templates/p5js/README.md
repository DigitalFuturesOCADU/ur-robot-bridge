# p5.js starter

A p5.js 2.x sketch connected to UR Robot Bridge, ready for your own motion.

1. Open UR Robot Bridge. Away from the lab it runs a fake robot.
2. Open `index.html` in a browser, or paste `sketch.js` into the [p5.js editor](https://editor.p5js.org) set to p5.js 2.x.
3. Tick **Drive** and move the mouse over the canvas. The orange ring is the target, the green dot is the tool.

Change `nextTarget()` in `sketch.js` to make your own motion. It returns a point in centimetres, or `null` to pause.

`AGENTS.md` tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder.
