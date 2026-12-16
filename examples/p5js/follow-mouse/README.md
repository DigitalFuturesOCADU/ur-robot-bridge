# Follow the mouse (p5.js)

Moves the arm's tool to follow the mouse, inside the workspace box.

1. Start the bridge. For now it runs against the fake robot:

   ```bash
   uv run ur-robot-bridge --config config/arm-a.example.toml --fake
   ```

2. Open `index.html` in a browser, or paste `sketch.js` into the [p5.js editor](https://editor.p5js.org) and switch the editor to p5.js 2.x.
3. Move the mouse over the canvas. The orange ring is the target you send. The green dot is where the tool is, from the bridge's `/state` messages.

Move the mouse off the canvas and the targets stop. After 250 ms the bridge pauses the arm, and it carries on when targets come back. A target far from the tool starts a slow approach. Space or the Stop button stops and latches. R or Resume clears it.

The canvas is the box seen from above, with screen right as +x and screen up as +y in the robot base frame. Check that this matches the room before using it on an arm.

Positions are in centimetres in the robot's own coordinates. Set `BOX_MIN` and `BOX_MAX` at the top of the sketch to your arm's box, which the bridge window shows under the 3D view.
