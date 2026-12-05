# ur-robot-bridge

A desktop app that lets creative coding tools drive a Universal Robots e-Series arm. Sketches in p5.js, three.js, TouchDesigner, Unity, Max, or an ESP32 send simple OSC or WebSocket messages. The bridge turns them into smooth, bounded motion on the arm, and sends robot state and touch events back.

It is being built for the Human-Robot Collaboration course in the Digital Futures program at OCAD University, and is meant to be useful beyond it.

> **Status:** early development. Milestones 1 and 2 are in place: limits, watchdog, follow mode, and OSC and WebSocket messages, all against a fake driver. Nothing talks to a robot or a simulator yet. See [SPEC.md](SPEC.md).

> **Not affiliated with Universal Robots.** This is an independent open-source project. It is not made, endorsed, or supported by Universal Robots A/S. "Universal Robots", "UR", and "PolyScope" are their trademarks.

## What it does

- **Target following.** Send a position inside a workspace box and the arm moves toward it, filtered and speed-limited.
- **Clip recording and playback.** Hand-guide the arm in freedrive, save the motion by name, and trigger it from any tool.
- **Touch events.** The wrist force sensor is turned into simple push, tap, and lean messages.
- **State out.** Tool position and status stream back to your sketch.
- **Simulator first.** Point it at URSim while you develop, then at the real arm for a supervised run.

## What it is not

**This is not a safety system.** The bridge keeps motion sensible. It clamps targets to a box, caps speed, and stops when messages stop. It runs on a laptop and can be edited, so it cannot be relied on to protect people. Safety comes from the robot's own safety configuration (speed and force limits, safety planes, reduced mode) set on the teach pendant, plus a risk assessment for your space and supervised operation.

## Supported setup

- Universal Robots e-Series arms on PolyScope 5. Developed against a UR10e on PolyScope 5.26 LTS.
- macOS on Apple Silicon and Windows x64. Intel Macs are not supported.
- One laptop per arm, on a wired connection.

PolyScope X support is not planned for the first version.

## Development

Needs Python 3.12 and [uv](https://docs.astral.sh/uv/).

```bash
uv sync
uv run pytest
```

Unit tests use a fake driver and need no robot, simulator, or network beyond loopback. The example config is in `config/arm-a.example.toml`.

Run the bridge against the fake robot:

```bash
uv run ur-robot-bridge --config config/arm-a.example.toml --fake
```

Then try the p5.js sender in [examples/p5js/follow-mouse](examples/p5js/follow-mouse).

## Licence

To be decided.
