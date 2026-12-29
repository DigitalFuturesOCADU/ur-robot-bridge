# ur-robot-bridge

A desktop app that lets creative coding tools drive a Universal Robots e-Series arm. Programs in p5.js, Processing, TouchDesigner, Unity, Blender, Python or three.js send simple OSC or WebSocket messages. An Arduino joins in through one of them. The bridge turns them into smooth, bounded motion on the arm, and sends robot state and touch events back.

It is being built for the Human-Robot Collaboration course in the Digital Futures program at OCAD University, and is meant to be useful beyond it.

> **Status:** early development. Limits, watchdog, follow mode, OSC and WebSocket messages, the UR driver, the status window, clips, the signed macOS app, and examples for each tool are in place, tested against a fake driver and URSim. The Windows build is planned for early 2027. It has not driven a real arm yet. See [SPEC.md](SPEC.md).

> **Not affiliated with Universal Robots.** This is an independent open-source project. It is not made, endorsed, or supported by Universal Robots A/S. "Universal Robots", "UR", and "PolyScope" are their trademarks.

**Students:** start with the [website](https://digitalfuturesocadu.github.io/ur-robot-bridge/): install, using the bridge, messages, examples, starters and the simulator. Its pages are in [site/](site/).

## What it does

- **One point at a time.** Send a position in centimetres and the arm goes there in a straight line and stops, like a MoveL on the pendant.
- **Target following.** Stream positions and the arm follows them live, clamped to a workspace box, filtered and speed-limited.
- **Clip recording and playback.** Hand-guide the arm in freedrive, save the motion by name, and trigger it from any tool.
- **Touch events (planned).** The wrist force sensor turned into simple push, tap, and lean messages. Not built yet, since it can only be tested on the arm.
- **Phones and tablets.** Scan a code in the window and move the arm from a phone, alone, in turns or as a group. For now with the fake robot and URSim only. The [Phones page](https://digitalfuturesocadu.github.io/ur-robot-bridge/phones.html) has the starters.
- **State out.** Tool position and status stream back to your sketch.
- **Simulator first.** Point it at URSim while you develop, then at the real arm for a supervised run.

## What it is not

**This is not a safety system.** The bridge keeps motion sensible. It clamps targets to a box, caps speed, and stops when messages stop. It runs on a laptop and can be edited, so it cannot be relied on to protect people. Safety comes from the robot's own safety configuration (speed and force limits, safety planes, reduced mode) set on the teach pendant, plus a risk assessment for your space and supervised operation.

## Supported setup

- Universal Robots e-Series arms on PolyScope 5. Developed against a UR10e on PolyScope 5.26 LTS.
- macOS 12 or newer on Apple Silicon. Windows x64 is planned. Intel Macs are not supported.
- One laptop per arm, on a wired connection.

PolyScope X support is not planned for the first version.

## The app

The packaged app is a DMG for macOS, on the [releases page](https://github.com/DigitalFuturesOCADU/ur-robot-bridge/releases/latest). An installer for Windows is planned for early 2027. Opened by itself, it reads the arm's config from `arm.toml` in its settings folder (`~/Library/Application Support/ur-robot-bridge/` on macOS, `%APPDATA%\ur-robot-bridge\` on Windows). An instructor puts it there on each lab laptop. Without one, the app runs the fake robot, so students can practise on their own laptops. Building it is described in [packaging/README.md](packaging/README.md).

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

The status window opens. Closing it stops the arm and quits the bridge. Then try the p5.js senders in order: [send-one-point](examples/p5js/send-one-point), [slow-generator](examples/p5js/slow-generator), and [follow-mouse](examples/p5js/follow-mouse).

[examples/](examples/) has senders for p5.js, Processing, TouchDesigner, Unity, Blender, Python and three.js, and for an Arduino through p5.js, three.js or TouchDesigner. [templates/](templates/) has a starter per tool for students to copy, each with an `AGENTS.md` for coding agents. The agent guide's shared part is `templates/_shared/bridge.md`; after editing it, run `uv run python scripts/sync_templates.py` to copy it into every template and the skill.

[skills/ur-robot-bridge](skills/ur-robot-bridge/) is a skill students install in their coding agent, for projects that did not begin with a starter. Its script watches the bridge while a program drives the fake robot and reports what was refused, clamped or paused. It refuses to run with URSim or a real arm.

Other options:

```bash
uv run ur-robot-bridge --status      # is a bridge running, and what is it doing?
uv run ur-robot-bridge --stop        # stop the arm and quit the running bridge
uv run ur-robot-bridge --config config/arm-a.example.toml --fake --no-window   # no window, Ctrl+C to quit
```

Only one bridge runs per laptop. A second one explains why it will not start.

Units: positions are centimetres in the robot's base frame, the same axes and origin as the pendant's Base view, and angles are degrees. The pendant shows millimetres, so divide its numbers by 10. `/move 0 -65 40` moves the gripper tip to 65 cm out from the base and 40 cm up, in a straight line, and stops there.

Two ways to move: `/move x y z` goes to one point and stops, like a MoveL on the pendant. It runs at 5 cm/s unless a speed share follows, as in `/move 0 -65 40 0 0.5` (yaw 0, half the speed cap), and replies `Arrived` when it gets there. `/target x y z` is for streaming: send it many times a second and the tool follows. If targets stop, the arm pauses. The window shows the box's corners under the 3D view. The config file uses centimetres and degrees too.

Tool angle: add degrees after x y z. `/target 0 -65 40 45` turns the tool 45° around the vertical, and `/target 0 -65 40 45 10 -15` also tilts it 10° about x and -15° about y. Leave them out to keep the tool in its configured orientation. Yaw is held to 90° and tilt to 30° either way unless the config says otherwise.

Looking: `/look lx ly lz distance` points the arm at a point like a desk lamp. The bridge places the tool on a line from 90 cm above the base to the look point, `distance` cm short of it, and turns it so the chosen tool axis points at it. `/look/axis +x 12` picks the axis and the length of a held object, which the bridge keeps in the box too. Stream `/look` like `/target`. See SPEC section 4b.

Gripper: `/gripper/open`, `/gripper/close`, or `/gripper 0.4` to close it 40%. Optional speed and force follow, each 0 to 1 of the config's caps, as in `/gripper/close 0.3 0.5`. The bridge sends `/gripper/state amount holding moving ready`. Senders are ignored while the arm is stopped. The window's Gripper card works at any time. Activate the gripper from the window or the pendant after power-up.

The window: under the 3D view, the Pendant line shows the same pose as the pendant's Move screen (Feature: Base), in mm and degrees. Try a point sends one `/move` and shows its text. Last messages lists what arrived and what the bridge did with it. Tuning and internal counters are in the collapsed Instructor section. Each WebSocket sender gets `/workspace` with the working area in cm when it connects; OSC senders can ask with `/workspace`.

Working area: the config's box is the full box, set per arm. While running, the window's Working area card or `/workspace/set x0 y0 z0 x1 y1 z1` makes a smaller box inside it, never a larger one. Only the window makes it larger again, and it resets to the full box at start-up.

Poses and clips: a pose is a saved waypoint. In the window's Poses and clips card, type a name, press Record by hand (freedrive) or Record from targets, then Save. Save pose keeps where the arm is now. Senders play clips with `/clip/play wave 0.5` and go to a pose with `/pose home`, or faster with `/pose home 0.5`. Files go in `~/Documents/ur-robot-bridge/clips/<arm name>` unless the config's `[clips]` section says otherwise.

### URSim

The bridge can drive URSim, Universal Robots' simulator, in Docker. Install Docker Desktop, then:

```bash
uv run python scripts/ursim.py up
```

The first start copies URSim's default programs into `ursim/`, which is not committed. Open the pendant at http://localhost:6080/vnc.html and confirm the safety configuration, once. The script waits for that, then sets URSim's TCP from the example config and its payload to the gripper's, powers on, releases the brakes and moves the tool into the box. It uses the same helper as the students' kit, `tools/ursim-kit/ursim_helper.py`, and never confirms the safety configuration itself.

```bash
uv run python scripts/ursim.py home     # move the tool into the box
uv run ur-robot-bridge --config config/arm-a.example.toml
uv run pytest -m ursim                  # integration tests, these move the simulated arm
```

`scripts/ursim.py` also has `status`, `unstop` (clear a protective stop) and `down`.

Students use the URSim kit in [tools/ursim-kit](tools/ursim-kit/) instead, which needs only Docker Desktop and points the packaged app at URSim while it runs. It also downloads Robotiq's gripper URCap from Robotiq and runs a stand-in gripper, so pendant programs with gripper steps run in simulation. The website's Simulator page walks through it.

### Website

The student website is plain HTML in [site/](site/), sharing `site/assets/site.css` and `site/assets/site.js`. To build its downloads (the URSim kit, the Animaquina station twin, and each example and starter, zipped into `site/downloads/`) and look at it:

```bash
uv run python scripts/build_site.py
uv run python -m http.server -d site 8000
```

`.github/workflows/pages.yml` publishes it to GitHub Pages on a push to `main`. `site/animaquina.html` is made from the Animaquina guide in `3dfiles/` with `scripts/import_animaquina.py`. Run it again after the guide changes. The station file for the download is in [twin/](twin/), and [tools/station-twin/](tools/station-twin/) makes and checks it. `tests/test_site.py` checks the pages' header, links and anchors, and that the kit's config matches the example.

## Licence

To be decided.
