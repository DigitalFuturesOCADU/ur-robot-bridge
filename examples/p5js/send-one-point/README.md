# Send one point (p5.js)

Sends one `/move` message. The arm goes to the point in a straight line and stops there, like a MoveL on the pendant.

1. Start the bridge. For now it runs against the fake robot:

   ```bash
   uv run ur-robot-bridge --config config/arm-a.example.toml --fake
   ```

2. Open `index.html` in a browser, or paste `sketch.js` into the [p5.js editor](https://editor.p5js.org) and switch the editor to p5.js 2.x.
3. Type x, y and z in centimetres, or click the canvas to pick x and y. Press Send /move.

The orange ring is the point you sent, and the green dot is where the tool is. The bridge's replies show at the bottom, newest last: `Moving to ...`, then `Arrived at ...`, or `Cannot move:` with the reason.

Points are in the pendant's Base frame, in centimetres. Pendant X -650 mm is x -65. The speed slider is a share of the 25 cm/s cap. The canvas is the box seen from above, with screen right as +x and screen up as +y. Check that this matches the room before using it on an arm.
