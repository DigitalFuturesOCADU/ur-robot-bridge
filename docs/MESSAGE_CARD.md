# Message card

Positions are in centimetres, in the pendant's Base frame. Angles are in degrees from fingers down. Speeds and amounts are from 0 to 1.

| Send | Arguments | What it does |
|---|---|---|
| `/move` | x y z, then optionally yaw, or yaw tilt_x tilt_y, then optionally speed | Go to one point in a straight line and stop there. Default speed 5 cm/s, speed 1 is 25 cm/s |
| `/target` | x y z, then optionally yaw, or yaw tilt_x tilt_y | Follow a live stream of points. Send 20 to 60 a second, or the arm pauses |
| `/look` | look point x y z, distance, optionally roll | Reach toward the look point and point the look axis at it from that far away, like a desk lamp. Stream it like `/target` |
| `/look/axis` | axis (`+x` `-x` `+y` `-y` `+z` `-z`), optionally object length | Which tool axis looks, and how far your object reaches past the gripper tip. Only while the arm is still |
| `/pose` | name, optional speed | Go to a pose saved in the window |
| `/clip/play` | name, optional speed (share of recorded speed) | Play a clip saved in the window |
| `/clip/stop` | | Stop a clip and hold |
| `/gripper` | amount (0 open, 1 closed), optional speed and force | Move the fingers. 0.4 means 40% closed |
| `/gripper/open`, `/gripper/close` | optional speed and force | Open or close fully |
| `/stop` | | Stop the arm |
| `/resume` | | Clear a stop your own `/stop` made |
| `/workspace` | | Ask for the working area |
| `/workspace/set` | two corners, x y z and x y z | Make the working area smaller, at least 5 cm each way. Only while the arm is still, with the tool inside it |
| `/workspace/reset` | | Back to the area set in the window, or the full box |

| Receive | Arguments | When |
|---|---|---|
| `/status` | text | When something changes, and in reply to every message but `/target` and `/look`: `Moving to ...`, `Arrived at ...`, `At pose: "name"`, `Cannot move: ...`, `Error: ...` |
| `/state` | x y z, mode, busy (0 or 1), yaw, tilt_x, tilt_y | 30 times a second. Mode is idle, move, approach, follow, paused, clip, record or stopped |
| `/gripper/state` | amount (0 to 1), then holding, moving, ready (each 0 or 1) | With `/state`, when a gripper answers |
| `/workspace` | min x y z, max x y z | When a WebSocket sender connects, and in reply to `/workspace`, `/workspace/set` and `/workspace/reset` |

## Sending

**WebSocket** at `ws://localhost:8765/ws`. Each message is JSON with an address and a list of arguments.

```js
socket.send(JSON.stringify({ address: "/move", args: [10, -65, 40] }));
```

**OSC** to port 9000 on the same computer. The bridge sends `/state` and `/status` back to port 9001.

```python
from pythonosc.udp_client import SimpleUDPClient

SimpleUDPClient("127.0.0.1", 9000).send_message("/move", [10, -65, 40])
```
