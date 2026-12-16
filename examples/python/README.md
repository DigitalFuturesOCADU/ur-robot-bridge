# Python examples

Two small scripts that talk to the bridge over OSC with [python-osc](https://pypi.org/project/python-osc/).

- `send_points.py` sends a short list of points with `/move`, one at a time. It waits for the bridge to say `Arrived` before sending the next, and prints every `/status` it gets.
- `figure_eight.py` asks for the box with `/workspace`, moves to the start of a slow figure eight in the middle of it, then streams `/target` 30 times a second along the eight. Ctrl+C sends `/stop`.

## Running them

1. Install [uv](https://docs.astral.sh/uv/) if you do not have it.
2. Start the bridge. For now it runs against the fake robot:

   ```bash
   uv run ur-robot-bridge --config config/arm-a.example.toml --fake
   ```

3. In another terminal, in this folder:

   ```bash
   uv run --with python-osc python send_points.py
   uv run --with python-osc python figure_eight.py
   ```

   uv fetches python-osc for the run. Nothing else to install.

4. Watch the arm in the bridge's window. Ctrl+C stops either script and sends `/stop`.

After a `/stop` from a script, send `/resume` (or press Resume in the window) before driving again.

## How they work

The scripts send to the bridge on UDP port 9000. The bridge answers on port 9001, so each script listens there in a background thread. Only one program at a time can listen on 9001. If a script says the port is in use, close the other program (another script, TouchDesigner, Max) first.

A `/move` goes to one point in a straight line and stops. `/target` is for live streams, 20 to 60 a second. If targets stop for a quarter of a second, the arm pauses where it is. A first target far from the tool starts a slow approach, which is why `figure_eight.py` uses a `/move` to get to the start.

Positions are in centimetres in the robot's base frame, the same axes as the pendant's Base view. Change `POINTS` in `send_points.py` or `PERIOD_S` and `SIZE` in `figure_eight.py`. Keep points inside the box the bridge window shows. Points outside are held at the nearest face.

For your own project, start from `templates/python/` instead.
