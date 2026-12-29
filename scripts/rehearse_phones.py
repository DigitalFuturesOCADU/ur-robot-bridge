"""Rehearse a class: two bridges with fake robots, and 30 simulated phones at once.

    uv run python scripts/rehearse_phones.py                              # the server in config.py
    uv run python scripts/rehearse_phones.py --server http://127.0.0.1:8787

Half the phones take turns in one room. The other half drive together in the
other, through a screen that averages them. It checks that each arm does what
its own room asks and nothing else, also when a driver vanishes and when someone
presses Stop, and measures how long messages take. Run it on the network the
class will use. It takes about 40 seconds, and prints what it uses of the
server's daily allowance.

It starts its own bridges, on their own ports, always with the fake robot.
Simulated phones say nothing about real ones: screens that lock, Wi-Fi that
drops, thirty radios in one room. Try those too.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import math
import re
import signal
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import aiohttp
from yarl import URL

REPO = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO / "src"))
from ur_robot_bridge.config import PHONE_SERVER  # noqa: E402
from ur_robot_bridge.room import room_server  # noqa: E402

EXAMPLE = REPO / "config" / "arm-a.example.toml"
FREE_REQUESTS = 100_000  # a day, for a whole Cloudflare account
failed = 0


def check(what: str, ok: bool, detail: str = "") -> None:
    global failed
    failed += not ok
    print(f"{'ok  ' if ok else 'FAIL'} {what}{f'  ({detail})' if detail else ''}", flush=True)


class Bridge:
    """The real program, as a class would run it, with the fake robot."""

    def __init__(self, name: str, port: int, server: str, folder: Path, session: aiohttp.ClientSession) -> None:
        self.name, self.session, self.http = name, session, port + 2
        text = EXAMPLE.read_text(encoding="utf-8").replace('name = "arm-a"', f'name = "{name}"')
        for key, value in (("osc_in", port), ("osc_out", port + 1), ("http", port + 2)):
            text = re.sub(rf"^{key} = \d+", f"{key} = {value}", text, flags=re.M)
        config = folder / f"{name}.toml"
        config.write_text(text, encoding="utf-8")
        self.log = open(folder / f"{name}.log", "w+", encoding="utf-8")
        command = [sys.executable, "-m", "ur_robot_bridge", "--config", str(config), "--fake", "--no-window", "--phones", server]
        self.process = subprocess.Popen(command, stdout=self.log, stderr=subprocess.STDOUT)

    async def status(self) -> dict:
        async with self.session.get(f"http://127.0.0.1:{self.http}/status") as r:
            return await r.json()

    async def tool(self) -> tuple[float, float]:
        x, y, *_ = (await self.status())["position"]
        return x * 100, y * 100

    async def room(self) -> dict:
        async def joined():
            phones = (await self.status())["server"]["phones"]
            return phones if phones["connected"] else None

        return await until(joined, f"{self.name} to join its room", 20)

    def stop(self) -> None:
        if self.process.poll() is None:
            self.process.send_signal(signal.SIGTERM)
            try:
                self.process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                self.process.kill()
        self.log.close()


class Phone:
    sent = 0  # by all of them

    def __init__(self, name: str, role: str = "phone") -> None:
        self.name, self.role, self.id = name, role, ""
        self.guests: dict[str, dict] = {}
        self.trips: list[float] = []

    async def join(self, session: aiohttp.ClientSession, server: str, room: str) -> "Phone":
        # The server compares the address as sent, so it goes out exactly as a browser sends it.
        self.ws = await session.ws_connect(URL(f"{server}/parties/share-room/{quote(f'robot:{room}', safe='')}", encoded=True))
        await self._send({"type": "hello", "app": "robot", "room": room, "shared": {}, "me": {"role": self.role, "name": self.name}, "quiet": self.role == "phone"})
        self.task = asyncio.create_task(self._listen())
        await until(lambda: self.id, f"{self.name} to join")
        return self

    async def _send(self, msg: dict) -> None:
        Phone.sent += 1
        await self.ws.send_json({"v": 2, **msg})

    async def _listen(self) -> None:
        async for frame in self.ws:
            if frame.type != aiohttp.WSMsgType.TEXT:
                continue
            msg = json.loads(frame.data)
            kind = msg.get("type")
            if kind in ("welcome", "presence"):
                self.id = self.id or (msg.get("clientId", "") if kind == "welcome" else "")  # others' news can come first
                self.guests = {g["id"]: dict(g.get("data") or {}) for g in msg.get("guests", [])}
            elif kind in ("patch", "batch") and msg.get("clientId") in self.guests:
                for op in msg.get("ops", [msg]):
                    if op.get("scope") == "me" and "path" in op:
                        self.guests[msg["clientId"]][op["path"]] = op.get("value")
                        if op["path"] == "at" and op.get("value"):
                            self.trips.append(time.time() - op["value"])

    async def emit(self, name: str, data) -> None:
        await self._send({"type": "emit", "name": name, "data": data})

    async def target(self, x: float, y: float) -> None:
        await self.emit("/target", {"args": [x, y, 40], "t": time.time() * 1000})

    async def set_me(self, **values) -> None:
        await self._send({"type": "batch", "ops": [{"scope": "me", "path": k, "value": v} for k, v in values.items()]})

    async def leave(self) -> None:
        await self.ws.close()


async def until(what, name: str, timeout: float = 10.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = what()
        if asyncio.iscoroutine(value):
            try:
                value = await value
            except (aiohttp.ClientError, KeyError, TypeError):
                value = None
        if value:
            return value
        await asyncio.sleep(0.05)
    raise TimeoutError(f"Timed out waiting for {name}")


def every(seconds: float, action) -> asyncio.Task:
    """Do action at a steady rate until cancelled."""

    async def go():
        while True:
            started = time.monotonic()
            try:
                await action()
            except (ConnectionResetError, aiohttp.ClientError):
                return
            await asyncio.sleep(max(0.0, seconds - (time.monotonic() - started)))

    return asyncio.create_task(go())


async def rehearse(server: str, count: int, seconds: float) -> None:
    with tempfile.TemporaryDirectory(prefix="rehearsal-") as folder:
        async with aiohttp.ClientSession(connector=aiohttp.TCPConnector(limit=0)) as session:
            bridges = [Bridge(n, p, server, Path(folder), session) for n, p in (("turns", 18900), ("together", 18910))]
            tasks: list[asyncio.Task] = []
            try:
                await _class(server, count, seconds, session, *bridges, tasks)
            except TimeoutError as e:
                check(str(e), False)
                for b in bridges:
                    print(f"--- {b.name}\n{Path(b.log.name).read_text(encoding='utf-8')[-1500:]}")
            finally:
                for t in tasks:
                    t.cancel()
                await asyncio.gather(*(asyncio.to_thread(b.stop) for b in bridges))


async def _class(server, count, seconds, session, turns: Bridge, together: Bridge, tasks: list) -> None:
    rooms = await asyncio.gather(turns.room(), together.room())
    check("each bridge has its own room", rooms[0]["room"] != rooms[1]["room"], f"{rooms[0]['short']}, {rooms[1]['short']}")
    if not all(r["proved"] for r in rooms):
        print("     This server cannot show which member is the robot. Redeploy it before using an arm.")

    half = count // 2
    a = await asyncio.gather(*(Phone(f"A{i}").join(session, server, rooms[0]["room"]) for i in range(half)))
    b = await asyncio.gather(*(Phone(f"B{i}").join(session, server, rooms[1]["room"]) for i in range(count - half - 1)))
    screen = await Phone("Screen", "screen").join(session, server, rooms[1]["room"])

    async def all_in():
        members = [len((await br.status())["server"]["phones"]["members"]) for br in (turns, together)]
        return members == [len(a), len(b) + 1]

    await until(all_in, "every phone to be in the room it scanned")
    check(f"{count} phones joined, each in the room it scanned", True)

    # Room 1: the first phone drives a slow circle, and everyone else tries to pull the arm away.
    start = time.monotonic()
    where = lambda: (8 * math.sin((time.monotonic() - start) * 0.6), -65 + 6 * math.sin((time.monotonic() - start) * 0.9))  # noqa: E731
    driver = a[0]
    tasks.append(driving := every(0.05, lambda: driver.target(*where())))
    await until(lambda: _driver(turns, driver.name), "the first phone to drive")
    tasks += [every(0.5, lambda p=p: p.target(-35, -88)) for p in a[1:]]
    await a[1].emit("/drive/ask", [])

    # Room 2: everyone holds a point and moves it a little, 5 times a second. The screen drives to the average.
    def wish(i: int):
        async def go():
            t = time.monotonic()
            await b[i].set_me(on=True, x=round(20 + 5 * math.sin(t + i), 1), y=round(-60 + 5 * math.cos(t + i), 1), at=time.time())

        return go

    tasks += [every(0.2, wish(i)) for i in range(len(b))]
    point = list(await together.tool())

    async def average():
        people = [g for g in screen.guests.values() if g.get("on") is True and "x" in g and "y" in g]
        for i, key in enumerate("xy"):
            goal = sum(g[key] for g in people) / len(people) if people else point[i]
            point[i] += max(-0.5, min(0.5, goal - point[i]))
        if people:
            await screen.target(*point)

    tasks.append(every(0.05, average))

    # Watch both arms.
    await asyncio.sleep(3)  # reach the paths first
    off, paused, polls, before = [], [0, 0], 0, Phone.sent
    clock = time.monotonic()
    while time.monotonic() - clock < seconds:
        s1, s2 = await asyncio.gather(turns.status(), together.status())
        polls += 1
        for i, s in enumerate((s1, s2)):
            paused[i] += s["mode"] != "follow"
        x, y = where()
        off.append(math.dist((x, y), [v * 100 for v in s1["position"][:2]]))
        await asyncio.sleep(0.1)
    rate = (Phone.sent - before) / (time.monotonic() - clock)
    x, y = await together.tool()

    check("room 1: the arm follows its driver, and nobody else pulls it", max(off) < 6, f"never more than {max(off):.1f} cm behind")
    check("room 2: the arm is at the group's average", math.dist((x, y), (20, -60)) < 4, f"{x:.1f}, {y:.1f}")
    check("neither arm paused", paused == [0, 0], f"{paused[0]} and {paused[1]} of {polls} looks")
    late = [(await br.status())["server"]["phones"]["late"] for br in (turns, together)]
    print(f"     Targets dropped for being late: {late[0]} and {late[1]}")
    trips = sorted(screen.trips)
    print(f"     Phone to screen: typically {1000 * statistics.median(trips):.0f} ms, 99 in 100 under {1000 * trips[int(0.99 * len(trips))]:.0f} ms, at worst {1000 * trips[-1]:.0f} ms, {len(trips)} messages")
    hour = rate * 3600 / 20  # Cloudflare counts 20 messages as one request
    print(f"     A class like this uses about {hour:,.0f} requests an hour, of {FREE_REQUESTS:,} a day on the free plan")

    # A driver vanishes, then someone presses Stop. The other room must not notice.
    driving.cancel()
    for task in tasks[1 : len(a)]:
        task.cancel()
    await driver.leave()
    await until(lambda: _mode(turns, "paused"), "room 1 to pause when its driver leaves")
    check("room 1: the arm pauses when its driver vanishes", True)
    check("room 2 carries on", (await together.status())["mode"] == "follow")
    tasks.append(every(0.05, lambda: a[1].target(0, -65)))
    await until(lambda: _driver(turns, a[1].name), "the next phone to drive")
    check("room 1: the next phone can drive", True)
    await b[0].emit("/stop", [])
    await until(lambda: _mode(together, "stopped"), "room 2 to stop")
    check("room 2: anyone can stop the arm", True)
    check("room 1 carries on", (await turns.status())["mode"] in ("follow", "approach"))
    await asyncio.gather(*(p.leave() for p in [*a[1:], *b, screen]), return_exceptions=True)


async def _mode(bridge: Bridge, mode: str) -> bool:
    return (await bridge.status())["mode"] == mode


async def _driver(bridge: Bridge, name: str) -> bool:
    members = (await bridge.status())["server"]["phones"]["members"]
    return any(m["driving"] and m["name"] == name for m in members)


def main() -> int:
    parser = argparse.ArgumentParser(description="Rehearse two bridges and many phones at once, with fake robots.")
    parser.add_argument("--server", default=PHONE_SERVER, help="the P5PhoneShare server")
    parser.add_argument("--phones", type=int, default=30, help="how many phones, over both rooms")
    parser.add_argument("--seconds", type=float, default=20, help="how long to drive for")
    args = parser.parse_args()
    if args.phones < 6:
        parser.error("--phones must be 6 or more")
    asyncio.run(rehearse(room_server(args.server), args.phones, args.seconds))
    print(f"{failed} failed" if failed else "All good")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
