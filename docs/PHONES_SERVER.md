# A phone server for the robots

Phones and bridges meet in rooms on a small Cloudflare server, P5PhoneShare. Its code is in the [p5-phone](https://github.com/npuckett/p5-phone) repository, in `companion/P5PhoneShare`. For now the bridge uses Atelier 1's. This is how to give the robots their own, and what to do when the phone libraries are released.

## Why a separate one

Cloudflare's free plan allows 100,000 requests a day for a whole account, whatever runs on it. If a crowd piece in another course uses them up, robot rooms stop too, until midnight UTC. So the robots need their own **account**, not only their own server. In the rehearsal, 30 phones sending all the time used about 25,000 requests an hour.

Do this before phones drive an arm. The server must also be the version that knows room owners, or a page in the room can pose as the robot.

## Deploy it

You need a Cloudflare account that has nothing else on it, and Node.js. The version with room owners is on p5-phone's `share-owner` branch until it is merged.

```bash
cd p5-phone/companion/P5PhoneShare
```

```bash
npm install
```

Sign in to the robots' account. This replaces the sign-in on this computer, so check which account it is before you deploy.

```bash
npx wrangler login
```

```bash
npx wrangler whoami
```

```bash
npx wrangler deploy --name ur-robot-share
```

It prints the address, `https://ur-robot-share.<your subdomain>.workers.dev`. Sign in to the other account again before you next deploy Atelier 1's server.

## Check it

From the bridge's folder, with the address it printed:

```bash
uv run python scripts/rehearse_phones.py --server https://ur-robot-share.YOUR-SUBDOMAIN.workers.dev
```

It runs two bridges with fake robots and 30 simulated phones for about 40 seconds. Every line must say `ok`. If it says "This server cannot show which member is the robot", the older version was deployed.

## Use it

Set `PHONE_SERVER` in `src/ur_robot_bridge/config.py` to the address, and build the app again. Pages do not change, since the scanned code carries the address. To try it on one laptop first, set `server` under `[phones]` in that laptop's config.

## When p5-phone and three-phone are released

The phone pages load the published libraries, now p5-phone 1.16.1 and three-phone 0.3.0. They work with both servers, but only newer versions can tell which member is the robot and send to it alone.

1. Change the version in the `<script>` tag of every page: `templates/phone-*/*.html` and `site/remote/index.html`. `tests/test_templates.py` checks that they agree.
2. Run the starters on a phone once more: `uv run python scripts/try_phones.py templates/phone-p5js-one`.

## Rehearse on campus

The simulated phones say nothing about real ones. Before a class uses this:

1. Run `scripts/rehearse_phones.py` on the lab's network, on the laptop the class will use, with Ethernet to the arm's switch plugged in and the arm off. Look for `FAIL`, for pauses, and for the slowest messages. The bridge pauses the arm after 250 ms without a target.
2. Open the app with the fake robot on two laptops. Let phones in on both, and scan each code with a few phones, some on Wi-Fi and some on mobile data. Check that the short name on each phone matches its window.
3. While someone drives, lock their phone, then try again with the phone put into flight mode. The arm must pause.
4. Press Stop on a phone that is not driving.
5. Turn off **The first to touch drives**, ask for a turn on two phones, and give turns from the window.
6. Try an iPhone and an Android phone, held upright and sideways.
