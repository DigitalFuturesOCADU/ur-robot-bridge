# Phones and tablets with the bridge: plan

2026-12-29. Steps 1 to 4 are built, for the fake robot and URSim. Steps 5 and 6 are ready and need the maintainer: real phones on campus, and a Cloudflare account. Step 7 is not started. The changes in step 3 are not released, so the live server and the published libraries are still the old ones. It covers the bridge, p5-phone, three-phone, and the Cloudflare server they share.

## The idea

**Every running bridge has its own room, and every room has one driver.**

- The bridge makes the room and shows its QR code. A phone joins a robot by scanning that robot's window.
- Many phones can be in the room. The bridge acts on one of them at a time, the driver.
- The student's page never names a robot. The same page drives the fake robot, URSim or an arm, depending on which code was scanned.

```
phone ───┐
phone ───┼──▶ room on Cloudflare ◀── bridge ──▶ fake robot, URSim or one arm
tablet ──┘    (one per bridge)       picks the driver, applies every limit
```

The bridge calls out to the room, as a phone does. It still listens only on its own laptop, so nothing on the network can connect to it, and `bind` stays as it is.

## What happens when several things run at once

| Situation | What happens |
|---|---|
| Two arms running in Room 301 | Two bridges, two rooms, two codes. A phone is in one or the other |
| Ten people testing with URSim or the fake robot | Ten rooms. None can reach another's robot |
| Two groups using the same page | The page has no room in it. The scanned code decides |
| Someone opens the page without scanning | "Scan the code in the bridge's window." It never falls back to a default room |
| Someone kept yesterday's link | Each time phones are turned on, the room is new. The old link reaches nobody |
| Two phones both want to move the arm | Only the driver's messages count. The other sees who is driving, and can ask |
| A sketch on the laptop runs while phones are on | The window has one switch, **Listen to: This laptop / Phones** |

Every phone shows the robot's name, a short room name that matches the window, and one of **Fake robot**, **Simulator** or **Real arm**.

Today the bridge does not choose between senders. I ran two sketches sending points 4 cm apart to the fake robot. Both were accepted and the arm settled where neither had asked. The switch and the driver fix that for laptop sketches too.

## Three kinds of interface

All three use the same page setup and the same messages.

1. **One person.** One phone joins and drives.
2. **Taking turns.** Many phones join, one drives. The others watch, and ask for a turn.
3. **Together.** Phones send their values to the room, and one page combines them (average, vote, one axis each). That page is the driver. This is Crowd Tilt's projector from Atelier 1, with an arm in place of the ball.

The bridge never blends people's input. How a group shares an arm is the design question, so it stays in the student's code.

**Keep this possible.** The driver is any member of the room, a phone or a page, and the bridge must never assume it is one person. A turn given in the window lasts through quiet spells, so a combining page keeps its place while nobody touches. `test_two_phones_can_steer_together_through_a_page_that_combines_them` guards this.

## What students write

```js
function setup() {
  createCanvas(windowWidth, windowHeight);
  robotSetup({ name: 'Ana' });          // the room comes from the scanned code
  enableRobotTap('Tap to join');
}

function draw() {
  background(255);
  if (robotFinger && robotMayDrive) {   // only while a finger is down
    robotTarget(robotAcross(robotFinger.x / width), robotDeep(robotFinger.y / height), 40);  // cm
  }
}
```

| Name | What it does |
|---|---|
| `robotConnected`, `robotName`, `robotKind` | Which robot this is. Kind is `fake`, `sim` or `real` |
| `robotFinger` | Where the finger is, while one is down |
| `robotDriving`, `robotMayDrive`, `robotDriver`, `robotAsk()`, `robotGive()` | Who is driving, asking for a turn, giving it up |
| `robotState`, `robotStatus`, `robotArea` | Position, status text and working area, from the bridge |
| `robotTarget()`, `robotMove()`, `robotGripper()`, `robotPose()`, `robotClip()` | The bridge's existing messages, with the same numbers |
| `robotStop()` | Works for anyone in the room, not only the driver |
| `robotAcross()`, `robotDeep()`, `robotUp()` | 0 to 1 mapped onto the working area |
| `robotStep()` | Glides from one point to another, so a jump is not refused |
| `shared`, `me`, `guests` | Unchanged from Share, for everything between the phones |

The whole list is in [templates/_shared/phones.md](../templates/_shared/phones.md).

A phone drives only while a finger is down. Lifting it ends the stream, and the arm pauses as it does today.

## Rules on the bridge

- Phone messages go through `Bridge.handle`, so every limit, the working area and the watchdog apply unchanged. No limit is raised.
- If the driver leaves, locks the phone, or loses the connection, the arm stops and the driver's place is free. If the bridge loses the room, anything a phone started stops.
- A streamed target carries the phone's time. One that arrives 0.2 s later than that phone's usual is dropped, so a burst after a network hiccup does not move the arm.
- Anyone in the room can stop. A stop from a phone is cleared at the window.
- Phones cannot change the working area or the look axis, resume, record, or save.
- Turning phones on is a button only the window can press, as Resume is. It is off each time the bridge starts.
- **On a real arm, two more steps.** The arm's config must allow phones, off by default, so the instructor decides. The person at the window then gives each driver their turn. With the fake robot and URSim the first to ask drives.

## What changes where

**P5PhoneShare, the server (p5-phone repo)**
- An owner. The bridge makes a secret key each time phones are let in, and the room's name ends in a fingerprint of it. The server checks the key and tells every phone which member is the owner, so no page can pose as the robot. The server stores nothing.
- The server chooses each phone's id. On the old server a page can ask for another phone's id and be taken for it.
- Events sent to one member. On the old server every phone gets every event.
- Older pages work with the new server, and the new libraries with the old one. It needs one redeploy.

**p5-phone and three-phone**
- The matching options: `shareEmit(name, data, { to })`, and `shareOwner`, the id of the member that owns the room. A page can see the owner and cannot be one, since a page has nowhere to keep a secret.
- `shareOn(name, fn)`, so an add-on can listen without taking the sketch's own `shareEvent()`.

**`phone-robot.js`, one new file in the bridge repo**
- The robot functions above. Both libraries have the same Share functions, so one file serves both, and it is versioned with the bridge's messages. Robot code stays out of the general libraries.

**The bridge**
- `room.py`: joins the room and passes messages in and state out. `phones.py` opens and closes it.
- `seat.py`: who is driving. The This laptop / Phones switch is `Bridge.listen_to`.
- A Phones section in the window: on and off, the QR code, who is in the room, who is driving, Give, Take back. The person at the window can paste their own page's address, and the code then opens that page.
- `[phones]` in the config: whether the window offers phones, the server's address, and the page the code opens. Whether phones may drive an arm comes with step 7.

**Starters**
- A ready-made remote on the bridge's site. The QR opens it by default, so a phone works before anyone writes code.
- One starter each for one person, taking turns, and together, in p5.js. One person and together in three.js. Each has an `AGENTS.md`, like the current starters.
- A Phones page on the bridge's site, and the skill updated.

## Order of work

1. **Prove it. Built.** The bridge joins a room and one phone moves the fake robot. Uses the current server and unchanged libraries. The bridge refuses arms. Still to try with a real phone.
2. **Driver and window. Built.** The switch, the driver, stops, late messages, and the Phones section with its code. Tests use a stand-in room and no network.
3. **Server and libraries. Built, not released.** Owner, ids, events to one member, on the branch `share-owner` of p5-phone and of three-phone. Checked on one Mac with old and new servers and libraries together. Left to do, by the maintainer: release both libraries and redeploy the server.
4. **Starters and pages. Built.** The remote, five starters, the Phones page, the skill. They go online with the next push to `main`, and the bridge needs a new release for students to have the Phones section. They work with the server and libraries of today, and with the ones from step 3.
5. **Rehearsal. Half done.** `scripts/rehearse_phones.py` runs two bridges and 30 simulated phones at once. It passed on this Mac, and through the Atelier 1 server from this Mac's Wi-Fi. Still to do: real phones on campus Wi-Fi with the fake robot. [PHONES_SERVER.md](PHONES_SERVER.md) has a list.
6. **A server for the robots. Ready to deploy.** [PHONES_SERVER.md](PHONES_SERVER.md) has the steps. It needs a Cloudflare account that only the maintainer can make. Once the proof works, launch one just for this course, so it is separate from Atelier 1. Cloudflare's daily limit covers a whole account, so it needs its own account to have its own allowance. Do this before step 7.
7. **Real arm.** Supervised, by you. Real arms stay refused in the code. Before that changes, the bridge must also refuse an arm on a server that has not confirmed it as the room's owner (`Room.proved`).

Steps 1, 2 and one-person starters would suit Live Control (February 25). Taking turns and Together would suit an advanced topic in Unit 3 (from March 25).

## Checked, and not checked

- **A class.** 30 simulated phones in two rooms for 20 seconds, through the Atelier 1 server from this Mac's Wi-Fi. Each arm followed its own room only. Neither paused. Phone to screen was typically 33 ms, 99 in 100 under 61 ms, and 231 ms at worst. 3 late targets were dropped. That class would use about 25,000 requests an hour.
- **The pages.** Every starter and the remote, in Chromium pretending to be a phone, with the bridge and the fake robot, on both the old and the new server and libraries.
- **Timing.** 900 messages, 20 a second, through the Atelier 1 server from this Mac's Wi-Fi. All arrived. Typically 28 ms one way, 115 ms at worst. The longest gap was 136 ms, and the bridge pauses at 250 ms.
- **Joining.** A Python program joined a local copy of the server, received a phone's message with its id, and was told when a phone left.
- **Not checked.** Campus Wi-Fi, mobile data, real phones, and an arm's laptop using Ethernet to the arm and Wi-Fi to the internet at once.

## Free plan limits

Cloudflare's free plan allows 100,000 requests a day for the whole account, and counts 20 messages as one request.

| Use | Requests an hour |
|---|---|
| One phone driving, 20 messages a second | 3,600 |
| One bridge reporting to its room, 5 a second | 900 |
| 30 phones sending together, 10 a second each | 54,000 |

Driving is cheap. Crowd pieces are not: two hours of the last row passes the daily limit, and then rooms stop working for everyone on that account until midnight UTC. So the together starter sends 5 a second and only on change. The bridge sends its position as events, not in `shared`, because the server saves `shared` every second and storage has its own daily limit.

## Decisions for you

1. **Which server?** Decided: the Atelier 1 server for testing, then one for the robots. Still open: which Cloudflare account it goes on.
2. **Who hands out turns on a real arm?** I suggest the person at the window, every time.
3. **Who clears a phone's stop?** I suggest only the window. Laptop sketches can still clear their own.
4. **Can phones be used away from the room?** The link works from anywhere. I suggest leaving that open for the fake robot and URSim, and relying on the person at the window for the arm.
