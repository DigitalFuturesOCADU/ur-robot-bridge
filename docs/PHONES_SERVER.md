# The phone server for the robots

Phones and bridges meet in rooms on a small Cloudflare server, P5PhoneShare. Its code is in the [p5-phone](https://github.com/npuckett/p5-phone) repository, in `companion/P5PhoneShare`. The robots have their own copy of it, `ur-robot-share`, separate from Atelier 1's.

## What it shares

It is on the maintainer's Cloudflare account, the same one as Atelier 1's server. The two have separate rooms and separate versions, but Cloudflare's free plan allows 100,000 requests a day for the **whole account**. If a crowd piece in another course uses them up, robot rooms stop too, until midnight UTC. In the rehearsal, 30 phones sending all the time used about 25,000 requests an hour.

If that becomes a problem, deploy it on an account of its own, or move this account to a paid plan.

## Deploy it

To deploy a new version, or on another account. You need Node.js and an up to date p5-phone.

```bash
cd p5-phone/companion/P5PhoneShare
```

```bash
npm install
```

Sign in, and check which account it is before you deploy.

```bash
npx wrangler login
```

```bash
npx wrangler whoami
```

The name matters. Without it, this updates Atelier 1's server.

```bash
npx wrangler deploy --name ur-robot-share
```

It prints the address, `https://ur-robot-share.<your subdomain>.workers.dev`.

## Check it

From the bridge's folder, with the address it printed:

```bash
uv run python scripts/rehearse_phones.py --server https://ur-robot-share.npuckett.workers.dev
```

It runs two bridges with fake robots and 30 simulated phones for about 40 seconds. Every line must say `ok`. If it says "This server cannot show which member is the robot", the older version was deployed.

## Use it on another address

Set `PHONE_SERVER` in `src/ur_robot_bridge/config.py` to the address, and build the app again. Pages do not change, since the scanned code carries the address. To try it on one laptop first, set `server` under `[phones]` in that laptop's config.

## When p5-phone or three-phone has a new version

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
