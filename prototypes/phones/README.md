# Drive the fake robot from phones

Steps 1 to 3 of [the phones plan](../../docs/PHONES_PLAN.md). A trial for us, not a starter for students.

```bash
uv run python prototypes/phones/start.py
```

The bridge opens with the fake robot. In its Phones section, press **Let phones in** and scan the code with a phone on the same Wi-Fi. Tap to join, and hold a finger in the box. Closing the window ends everything.

- It works with the fake robot only. The bridge refuses to let phones in for URSim or an arm.
- **Listen to** switches between programs on the laptop and phones. The other side is ignored, except for Stop. The arm stops at each switch.
- One member of the room drives. The first to touch drives, and after 10 seconds of quiet someone else can. Turn that off and only the window gives turns.
- When the driver leaves, loses the connection or loses the turn, the arm stops.
- Stop works from any phone in the room. Resume is in the bridge's window.
- Targets that arrive more than 0.2 s later than that phone's usual are dropped.
- It uses the Atelier 1 server. `--server` takes another address.
- That server is still the old one, so a page in the room could pose as the robot. The bridge says so when it joins. With the server from p5-phone's `share-owner` branch it cannot.
