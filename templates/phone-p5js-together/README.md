# Drive the robot together

Everyone moves the arm at once. Each phone sends the point it wants, and a page on a laptop goes to the average.

1. Put this folder on a web host that phones can open, such as GitHub Pages.
2. Open UR Robot Bridge. Away from the lab it runs a fake robot. In **Phones**, paste your page's address, press **Set**, then **Let phones in**.
3. On a laptop, press **Copy link** in the bridge's window, open it, and click **Open the screen here instead**. Click to join. That page drives.
4. On each phone, scan the code and tap to join. Hold a finger on the screen.

To try it on one laptop first, serve the folder there, for example with VS Code's Live Server, and set that address. Then **Copy link** opens it in a browser, and the mouse acts as a finger. The p5.js editor does not work for this, because its pages do not pass the room on to the sketch.

Lifting the finger pauses the arm. **Stop** on any phone stops it, and it is cleared in the bridge's window.

## Make it yours

- Change `whatIWant()` in `sketch.js` for what each phone sends, and `combine()` in `screen.js` for how the group shares the arm: an average, a vote, the newest, the slowest.
- The arm stops when the screen's page is closed or hidden, since the screen is the driver.
- Leave `phone-robot.js` as it is. It joins the robot, and draws the bar and the Stop button. `AGENTS.md` lists its functions.

`AGENTS.md` also tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder.
