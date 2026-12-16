# Slow generator (p5.js)

Sends a new point every two seconds as a `/move`. The arm goes to each one and holds until the next. Any program that makes points over time, from a timer, a dataset, or a slow sensor, can work this way.

1. Start the bridge. For now it runs against the fake robot:

   ```bash
   uv run ur-robot-bridge --config config/arm-a.example.toml --fake
   ```

2. Open `index.html` in a browser, or paste `sketch.js` into the [p5.js editor](https://editor.p5js.org) and switch the editor to p5.js 2.x.
3. Press Start. Pause stops sending, and the arm holds at its last point. Stop the arm sends `/stop`, and Start clears it with `/resume`. A stop made in the bridge's window is cleared there.

The points sit on a ring in the middle of the box, rising and falling 5 cm. Change `EVERY_MS`, `SPEED`, `POINTS` and `RADIUS` at the top of the sketch, or replace `pointAt()` with your own.

A new `/move` replaces the one under way, so if a move takes longer than `EVERY_MS` the arm heads for the new point before reaching the old one. To be sure each point is reached, send the next one when `/status` says `Arrived`.

Streaming points with `/target` many times a second is different. See [follow-mouse](../follow-mouse/).
