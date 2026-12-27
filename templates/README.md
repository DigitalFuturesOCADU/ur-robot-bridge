# Starter templates

One starter per tool. Copy the folder for your tool, rename the copy, and work in it.

| Tool | Folder | Talks to the bridge over |
|---|---|---|
| p5.js | [p5js](p5js/) | WebSocket |
| Processing | [processing](processing/) | OSC, with the oscP5 library |
| TouchDesigner | [touchdesigner](touchdesigner/) | OSC |
| Unity | [unity](unity/) | WebSocket |
| Blender | [blender](blender/) | OSC |
| Python | [python](python/) | OSC |
| three.js | [threejs](threejs/) | WebSocket |

Every starter does the same few things:

- Connects to UR Robot Bridge on this laptop and shows whether it is connected.
- Reads the working area and the tool's position from the bridge.
- Only sends targets after you turn **Drive** on. Opening the project never moves the arm.
- Has **Stop**, and **Resume** for a stop it made itself.
- Leaves one function for you to change, the one that makes the next point.

Each folder's README says how to run it. Each also has an `AGENTS.md`, which tells a coding agent (Claude Code, Codex, Cursor and others) how the bridge works and what it must never do, and a `CLAUDE.md` that points Claude Code to it. Keep both in your copy.

For a project that did not begin with a starter, the skill in [skills/ur-robot-bridge](../skills/ur-robot-bridge/) gives an agent the same guide, and a script that checks a program against the fake robot.

Finished examples for each tool are in [examples/](../examples/).

## For maintainers

The shared part of every `AGENTS.md` is [_shared/bridge.md](_shared/bridge.md). Edit it there, then run `uv run python scripts/sync_templates.py` to copy it into each template and the skill. `tests/test_templates.py` fails while a copy is out of date.
