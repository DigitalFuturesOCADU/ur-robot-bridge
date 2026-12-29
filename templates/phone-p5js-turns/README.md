# Take turns driving the robot

Many phones join and one drives. The others leave a mark where they would go, and ask for a turn. The driver sees every mark.

1. Put this folder on a web host that phones can open, such as GitHub Pages.
2. Open UR Robot Bridge. Away from the lab it runs a fake robot. In **Phones**, paste your page's address, press **Set**, then **Let phones in**.
3. Scan the code with each phone, type a name and join. The first to touch the pad drives.

To try it on one laptop first, serve the folder there, for example with VS Code's Live Server, and set that address. Then **Copy link** opens it in a browser, and the mouse acts as a finger. The p5.js editor does not work for this, because its pages do not pass the room on to the sketch.

Lifting the finger pauses the arm. **Stop** on any phone stops it, and it is cleared in the bridge's window.

## Make it yours

- Change `nextTarget()` for how the driver moves the arm, and `whileWaiting()` for what everyone else can do.
- To hand out turns yourself, turn off **The first to touch drives** in the bridge's window. Each phone that asks gets a **Give turn** button there.
- Leave `phone-robot.js` as it is. It joins the robot, and draws the bar and the Stop button. `AGENTS.md` lists its functions.

`AGENTS.md` also tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder.
