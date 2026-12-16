# Drag a target (three.js)

A 3D view of the working area. Drag the orange sphere with the arrows, and while **Drive** is ticked the page streams its position to the bridge as `/target`. The green sphere is the tool, from the bridge's `/state`.

1. Start the bridge. For now it runs against the fake robot:

   ```bash
   uv run ur-robot-bridge --config config/arm-a.example.toml --fake
   ```

2. Serve this folder and open it in a browser. Browsers will not load `main.js` as a module from a file opened from disk, so use a small local server. In this folder:

   ```bash
   python3 -m http.server 8000
   ```

   Then open <http://localhost:8000>. The Live Server extension in VS Code works too.

3. Drag with the left mouse button on a coloured arrow or square to move the target. Drag anywhere else to turn the view, scroll to zoom, right-drag to pan.
4. Tick **Drive**. The arm follows the target. **Stop** or the space bar sends `/stop` and unticks Drive.

## What to notice

- The grey box is the working area the bridge reports with `/workspace`. The page keeps the target inside it.
- The page sends at most 30 targets a second, and only while the target has moved or the tool has not caught up. When you let go and the tool arrives, the targets stop and the bridge shows `paused`. Drag again and it carries on.
- A fast drag is sent in steps of at most 2 cm, because the bridge refuses jumps over 5 cm.
- A target far from the tool, for example after a long drag with Drive off, starts a slow approach.
- Until you first drag it, the target sits on the tool, so ticking Drive does not move the arm.

## The two coordinate frames

three.js has Y up. The robot's base frame has Z up, with the table in front of the robot at negative y. One three.js unit is 1 cm, and the page converts in one place:

```js
robot (x, y, z) = (three.x, -three.z, three.y)
```

The labelled arrows at the base marker show robot +x, +y and +z. They use the same colours as the drag arrows: red for x, blue for y, green for z (up). Check that this matches the room before using it on an arm.
