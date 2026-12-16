# Python starter

A Python program connected to UR Robot Bridge over OSC, ready for your own motion.

1. Install [uv](https://docs.astral.sh/uv/) if you do not have it.
2. Open UR Robot Bridge. Away from the lab it runs a fake robot.
3. In this folder, run:

   ```bash
   uv run main.py
   ```

   uv sets up Python 3.12 and python-osc the first time.

4. The program asks the bridge for its box, then waits. Press Enter to start driving. The tool draws a slow circle in the middle of the box. Ctrl+C stops the arm.

Change `next_target(t)` in `main.py` to make your own motion. It gets the seconds since you pressed Enter and returns a point `(x, y, z)` in centimetres, or `None` to pause. `box` holds the working area from the bridge.

If the arm is stopped when you start, type `r` and Enter to send `/resume`, or resume in the bridge's window.

The program listens for the bridge's answers on UDP port 9001. Only one program at a time can listen there, so close other bridge programs first.

`AGENTS.md` tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must not do. `CLAUDE.md` points Claude Code at it. Keep both in the folder.
