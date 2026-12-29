"""Phones driving the fake robot through a room, with a stand-in room server on this computer."""

import asyncio
import json
import time
from pathlib import Path
from types import SimpleNamespace
from urllib.parse import parse_qs

import aiohttp
import pytest
from aiohttp import web

from ur_robot_bridge import app as bridge_app
from ur_robot_bridge.bridge import Bridge
from ur_robot_bridge.config import PHONE_PAGE, PHONE_SERVER, load_config
from ur_robot_bridge.driver.fake import FakeDriver
from ur_robot_bridge.messages import Message
from ur_robot_bridge.phones import PhoneSettings, Phones, page_address
from ur_robot_bridge.room import Arrivals, Room, RoomError, new_room, owner_tag, room_server, short_name
from ur_robot_bridge.seat import Seat
from ur_robot_bridge.servers import Servers
from ur_robot_bridge.window_api import WindowApi

from .test_servers import make_config_with_free_ports

EXAMPLE = Path(__file__).resolve().parents[1] / "config" / "arm-a.example.toml"
NEAR = [2, -65, 40]  # cm, 2 cm from where the fake arm starts


class StandInServer:
    """Enough of P5PhoneShare for these tests: hello, welcome, presence, emit, and me patches.

    old is the server before rooms had owners and events could go to one member.
    """

    def __init__(self, old=False, refuse=False):
        self.old, self.refuse = old, refuse
        self.owner = None
        self.members = {}  # id: (socket, me)
        self.paths = set()
        self.count = 0

    async def __aenter__(self):
        app = web.Application()
        app.router.add_get("/parties/share-room/{room}", self._join)
        self.runner = web.AppRunner(app)
        await self.runner.setup()
        site = web.TCPSite(self.runner, "127.0.0.1", 0)
        await site.start()
        self.url = f"http://127.0.0.1:{site._server.sockets[0].getsockname()[1]}"
        return self

    async def __aexit__(self, *exc):
        await self.drop_all()
        await self.runner.cleanup()

    async def drop_all(self):
        for ws, _ in list(self.members.values()):
            await ws.close()

    async def _tell(self, msg, but=None):
        for i, (ws, _) in list(self.members.items()):
            if i != but and not ws.closed:
                await ws.send_json({"v": 2, **msg})

    def _guests(self):
        return [{"id": i, "data": me} for i, (_, me) in self.members.items()]

    def _owner(self):
        return {} if self.old else {"owner": self.owner}

    async def _join(self, request):
        self.paths.add(request.raw_path)
        tag = request.match_info["room"].partition(".")[2]
        ws = web.WebSocketResponse()
        await ws.prepare(request)
        self.count += 1
        me_id = f"c{self.count}"
        async for frame in ws:
            msg = json.loads(frame.data)
            if msg["type"] == "hello":
                if not self.old and not self.refuse and "owner" in msg and owner_tag(msg["owner"]) == tag:
                    self.owner = me_id
                more = {} if self.old else {"direct": True, **self._owner()}
                await ws.send_json({"type": "welcome", "v": 2, "clientId": me_id, "guests": self._guests(), **more})
                self.members[me_id] = (ws, msg["me"])
                await self._tell({"type": "presence", "guests": self._guests(), "joined": me_id, **self._owner()}, but=me_id)
            elif msg["type"] == "emit" and "to" in msg and not self.old:
                await self.members[msg["to"]][0].send_json({**msg, "clientId": me_id})
            elif msg["type"] == "emit":
                await self._tell({**msg, "clientId": me_id}, but=me_id)
            elif msg["type"] in ("patch", "batch"):
                for op in msg.get("ops", [msg]):
                    self.members[me_id][1][op["path"]] = op["value"]
                await self._tell({**msg, "clientId": me_id}, but=me_id)
        self.members.pop(me_id, None)
        if self.owner == me_id:
            self.owner = None
        await self._tell({"type": "presence", "guests": self._guests(), "left": me_id, **self._owner()})
        return ws

    @property
    def robot(self):
        return next((me for _, me in self.members.values() if me.get("role") == "robot"), None)


class Phone:
    def __init__(self, session, url, name):
        self.session, self.url, self.name, self.heard = session, url, name, []

    async def join(self, role="phone"):
        self.ws = await self.session.ws_connect(self.url)
        await self.ws.send_json({"type": "hello", "v": 2, "me": {"role": role, "name": self.name}, "shared": {}})
        self.welcome = await self.ws.receive_json()
        self.id = self.welcome["clientId"]
        self.task = asyncio.create_task(self._listen())
        return self

    async def _listen(self):
        async for frame in self.ws:
            self.heard.append(json.loads(frame.data))

    async def send(self, address, *args):
        await self.ws.send_json({"type": "emit", "v": 2, "name": address, "data": list(args)})

    async def hold(self, target, seconds):
        for _ in range(int(seconds * 20)):
            await self.target(*target)
            await asyncio.sleep(0.05)

    async def target(self, *args, ago=0.0):
        """As the page sends it, with the phone's clock, which is an hour off."""
        data = {"args": list(args), "t": (time.time() + 3600 - ago) * 1000}
        await self.ws.send_json({"type": "emit", "v": 2, "name": "/target", "data": data})

    async def set_me(self, **values):
        ops = [{"scope": "me", "path": k, "value": v} for k, v in values.items()]
        await self.ws.send_json({"type": "batch", "v": 2, "ops": ops})

    async def leave(self):
        await self.ws.close()

    def got(self, address):
        return [m["data"] for m in self.heard if m["type"] == "emit" and m["name"] == address]


class Setup:
    def __init__(self, old=False):
        self.old = old

    async def __aenter__(self):
        self.server = await StandInServer(self.old).__aenter__()
        self.config = make_config_with_free_ports()
        self.driver = FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))
        self.bridge = Bridge(self.config, self.driver)
        self.servers = Servers(self.bridge, self.config, phones=PhoneSettings(self.server.url, "https://me.github.io/remote/?room=old"))
        self.api = WindowApi(self.bridge, self.servers.phones)
        self.bridge.start()
        await self.servers.start()
        self.session = aiohttp.ClientSession()
        await self.let_in()
        return self

    async def window(self, name, *args):
        """Press something in the window. pywebview calls from another thread."""
        return await asyncio.to_thread(getattr(self.api, name), *args)

    async def let_in(self):
        assert (await self.window("phones_open"))["ok"]
        await until(lambda: self.room.connected)

    @property
    def room(self):
        return self.servers.phones.room

    async def __aexit__(self, *exc):
        await self.session.close()
        self.bridge.stop("test over")
        await self.servers.stop()
        self.bridge.shutdown()
        await self.server.__aexit__()

    async def phone(self, name="Ana"):
        phone = await Phone(self.session, self.room._url(), name).join()
        await until(lambda: phone.id in self.room._phones)
        return phone

    @property
    def x(self):
        return self.bridge.gate.actual_pose()[0] * 100

    @property
    def mode(self):
        return self.bridge.mode


async def until(check, timeout=4.0):
    end = time.monotonic() + timeout
    while not check():
        assert time.monotonic() < end, "timed out"
        await asyncio.sleep(0.01)


def run(test, old=False):
    async def go():
        async with Setup(old) as s:
            await test(s)

    asyncio.run(go())


def test_one_phone_moves_the_fake_robot_and_sees_it_move():
    async def go(s):
        ana = await s.phone()
        await ana.hold(NEAR, 1.5)
        assert s.x == pytest.approx(2, abs=0.3)
        assert ana.got("/state")[-1][0] == pytest.approx(2, abs=0.5)
        assert ana.got("/workspace")[0] == [-40, -90, 15, 40, -40, 65]
        assert s.server.robot["driver"] == ana.id
        assert s.server.robot["kind"] == "fake"
        assert s.bridge.snapshot()["recent"][0]["source"] == "phone"
        await until(lambda: s.mode == "paused")  # the finger lifted

    run(go)


def test_the_join_link_leads_to_the_same_room_as_p5_phone():
    async def go(s):
        link = parse_qs(s.room.join_query())
        assert link == {"shareHost": [s.server.url], "room": [s.room.name], "app": ["robot"]}
        # p5-phone's address for that link. The server compares the path as it was sent.
        assert s.server.paths == {f"/parties/share-room/robot%3A{s.room.name}"}

    run(go)


def test_only_one_phone_drives_and_the_other_takes_over_when_it_leaves():
    async def go(s):
        ana, ben = await s.phone("Ana"), await s.phone("Ben")
        await ana.target(*NEAR)
        await until(lambda: s.room.seat.driver == ana.id)
        before = s.bridge.messages_in
        await ben.hold([-2, -65, 40], 0.3)
        assert s.room.seat.driver == ana.id
        assert s.bridge.messages_in == before
        await ana.leave()
        await until(lambda: s.room.seat.driver is None)
        await ben.target(-2, -65, 40)
        await until(lambda: s.room.seat.driver == ben.id)

    run(go)


def test_a_quiet_driver_gives_way():
    async def go(s):
        now = [100.0]
        s.room._clock = lambda: now[0]
        ana, ben = await s.phone("Ana"), await s.phone("Ben")
        await ana.target(*NEAR)
        await until(lambda: s.room.seat.driver == ana.id)
        now[0] += 11
        await ben.target(*NEAR)
        await until(lambda: s.room.seat.driver == ben.id)

    run(go)


def test_the_arm_stops_when_the_driver_leaves_during_a_move():
    async def go(s):
        ana = await s.phone()
        await ana.send("/move", 30, -65, 40)  # runs to its end without the watchdog
        await until(lambda: s.mode == "move")
        await ana.leave()
        await until(lambda: s.mode == "paused")
        assert not s.bridge.gate.latched
        assert s.x < 20

    run(go)


def test_the_arm_stops_when_the_room_is_lost_and_the_bridge_rejoins():
    async def go(s):
        ana = await s.phone()
        await ana.send("/move", 30, -65, 40)
        await until(lambda: s.mode == "move")
        await s.server.drop_all()
        await until(lambda: s.mode == "paused")
        assert s.room.seat.driver is None
        await until(lambda: s.room.connected and s.server.robot)

    run(go)


def test_any_phone_can_stop_but_none_can_resume():
    async def go(s):
        ana, ben = await s.phone("Ana"), await s.phone("Ben")
        await ana.send("/move", 30, -65, 40)
        await until(lambda: s.mode == "move")
        await ben.send("/stop")
        await until(lambda: s.bridge.gate.latched)
        await ana.send("/resume")
        await ana.target(*NEAR)
        await until(lambda: any("cannot send /resume" in d[0] for d in ana.got("/status")))
        assert s.bridge.gate.latched
        assert not s.bridge.gate.sender_can_resume

    run(go)


@pytest.mark.parametrize("address", ["/workspace/set", "/workspace/reset", "/look/axis", "/resume", "/made/up"])
def test_phones_cannot_send_anything_else(address):
    async def go(s):
        ana = await s.phone()
        before = s.bridge.messages_in
        await ana.send(address, -10, -70, 30, 10, -50, 50)
        await until(lambda: any(address in d[0] for d in ana.got("/status")))
        assert s.bridge.messages_in == before
        assert s.room.seat.driver is None

    run(go)


def test_bad_messages_move_nothing_and_do_not_flood_the_room():
    async def go(s):
        ana = await s.phone()
        for _ in range(20):
            await ana.target("left", None, {"x": 1})
        await ana.ws.send_str(json.dumps({"type": "emit", "v": 2, "name": "/move", "data": {"x": 1}}))
        await ana.ws.send_str(json.dumps({"type": "emit", "v": 2, "name": 7}))
        await until(lambda: len([d for d in ana.got("/status") if d[0].startswith("Error")]) >= 2)
        await asyncio.sleep(0.2)
        assert len([d for d in ana.got("/status") if d[0].startswith("Error")]) == 2
        assert s.x == pytest.approx(0, abs=0.1)

    run(go)


def test_the_working_area_holds_for_phones():
    async def go(s):
        ana = await s.phone()
        await ana.send("/move", 500, -65, 40)
        await until(lambda: s.bridge.snapshot()["target"])
        assert s.bridge.snapshot()["target"]["accepted"][0] <= 0.4 + 1e-9

    run(go)


class NotTheFakeDriver(FakeDriver):
    pass


@pytest.mark.parametrize("robot, kind", [
    ({"target": "sim"}, "sim"),
    ({"target": "robot", "host": "arm.invalid"}, "real"),
    ({"target": "sim", "sim_host": "arm.invalid"}, "real"),  # a simulator's setting that leads off this computer
])  # fmt: skip
def test_a_room_never_opens_for_an_arm(robot, kind):
    config = make_config_with_free_ports(robot={"name": "test", **robot})
    bridge = Bridge(config, NotTheFakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0)))
    assert bridge.robot_kind == kind
    settings = PhoneSettings("https://example.workers.dev")
    if kind == "sim":
        assert Room(bridge, settings.server) and Phones(bridge, settings)
        return
    for make in (lambda: Room(bridge, settings.server), lambda: Phones(bridge, settings)):
        with pytest.raises(RoomError, match="not with an arm"):
            make()


def test_phones_on_an_arm_refuses_before_connecting(monkeypatch, capsys, tmp_path):
    monkeypatch.setattr(bridge_app, "_check_single_instance", lambda config: pytest.fail("went on to connect"))
    text = EXAMPLE.read_text(encoding="utf-8")
    config = tmp_path / "arm.toml"
    config.write_text(text.replace('target = "sim"', 'target = "robot"').replace('host = ""', 'host = "arm.invalid"', 1))
    assert load_config(config).robot.address == "arm.invalid"
    assert bridge_app.main(["--config", str(config), "--no-window", "--phones"]) == 1
    assert "not with an arm" in capsys.readouterr().err


def phone_settings(*argv, robot=None, phones=None):
    config = make_config_with_free_ports(**({"robot": robot} if robot else {}), **({"phones": phones} if phones else {}))
    args = SimpleNamespace(phones=None, phone_page=None, no_window=False)
    for key, value in argv:
        setattr(args, key, value)
    return bridge_app._phone_settings(args, config, fake=robot is None)


def test_the_window_offers_phones_unless_the_config_says_no_or_it_drives_an_arm():
    settings = phone_settings()
    assert settings == PhoneSettings(PHONE_SERVER, PHONE_PAGE, open_at_start=False)
    assert phone_settings(robot={"name": "a", "target": "sim"}) == settings
    assert phone_settings(robot={"name": "a", "target": "robot", "host": "arm.invalid"}) is None
    assert phone_settings(phones={"enabled": False}) is None
    mine = {"server": "https://mine.workers.dev", "page": "https://me.github.io/piece/"}
    assert phone_settings(phones=mine) == PhoneSettings(mine["server"], mine["page"])


def test_only_asking_for_phones_lets_them_in_without_a_window():
    assert not phone_settings(("no_window", True)).open_at_start
    assert phone_settings(("no_window", True), ("phones", "")).open_at_start
    assert not phone_settings(("phones", "")).open_at_start  # the window has the button
    assert phone_settings(("phones", "http://127.0.0.1:8787")).server == "http://127.0.0.1:8787"


def test_the_server_address_must_be_https():
    assert room_server("https://a.workers.dev/") == "https://a.workers.dev"
    assert room_server("http://127.0.0.1:8787") == "http://127.0.0.1:8787"
    for bad in ("http://a.workers.dev", "a.workers.dev", "", "file:///etc"):
        with pytest.raises(RoomError):
            room_server(bad)


def test_every_run_has_a_new_room():
    assert len({new_room()[0] for _ in range(500)}) == 500


def test_phones_are_not_possible_unless_asked_for():
    config = make_config_with_free_ports()
    assert Servers(Bridge(config, FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0))), config).phones is None


# Who drives


def test_two_phones_can_steer_together_through_a_page_that_combines_them():
    """The bridge follows one member of the room, and that member can be a page.

    Phones keep their own values in `me`, as in Share, and the page sends the
    average. Nothing in the bridge should ever make this impossible.
    """

    async def go(s):
        ana, ben, page = await s.phone("Ana"), await s.phone("Ben"), await s.phone("Everyone")
        await s.window("phones_give", page.id)
        await ana.set_me(x=0)
        await ben.set_me(x=4)
        await until(lambda: sum("x" in me for _, me in s.server.members.values()) == 2)
        for _ in range(30):
            xs = [me["x"] for _, me in s.server.members.values() if "x" in me]  # what guests holds in the page
            await page.target(sum(xs) / len(xs), -65, 40)
            await asyncio.sleep(0.05)
        assert s.x == pytest.approx(2, abs=0.3)
        assert s.server.robot["driver"] == page.id
        await ana.leave()  # someone leaves, and the rest carry on
        await until(lambda: ana.id not in s.room._phones)
        await page.hold([4, -65, 40], 1.5)
        assert s.x == pytest.approx(4, abs=0.3)

    run(go)


def test_the_window_gives_turns_and_takes_them_back():
    async def go(s):
        ana, ben = await s.phone("Ana"), await s.phone("Ben")
        await ana.send("/move", 30, -65, 40)
        await until(lambda: s.mode == "move")
        await ben.send("/drive/ask")
        await until(lambda: ben.id in s.server.robot["asking"])
        assert (await s.window("phones_give", ben.id))["ok"]
        await until(lambda: s.server.robot["driver"] == ben.id and s.server.robot["asking"] == [])
        assert s.mode == "paused"  # what Ana started has stopped
        await ben.hold(NEAR, 0.2)
        await s.window("phones_take_back")
        assert s.room.seat.driver is None
        before = s.bridge.messages_in
        await ben.hold(NEAR, 0.3)  # still touching, and no longer driving
        assert s.bridge.messages_in == before
        await until(lambda: s.server.robot["firstTouch"] is False)
        await s.window("phones_first_touch", True)
        await ben.target(*NEAR)
        await until(lambda: s.room.seat.driver == ben.id)

    run(go)


def test_giving_up_the_turn_stops_the_arm():
    async def go(s):
        ana = await s.phone()
        await ana.send("/move", 30, -65, 40)
        await until(lambda: s.mode == "move")
        await ana.send("/drive/give")
        await until(lambda: s.mode == "paused")
        assert s.room.seat.driver is None

    run(go)


def test_a_given_turn_is_kept_through_quiet_and_a_taken_one_is_not():
    now = [0.0]
    seat = Seat(lambda: now[0])
    assert seat.may_drive("a") and not seat.may_drive("b")
    now[0] = 11
    assert seat.may_drive("b")
    seat.give("a")
    now[0] = 1000
    assert not seat.may_drive("b") and seat.may_drive("a")


def test_phones_with_the_same_name_can_be_told_apart():
    async def go(s):
        for _ in range(3):
            await s.phone("Phone")
        assert sorted(s.room._phones.values()) == ["Phone", "Phone 2", "Phone 3"]

    run(go)


# The laptop or phones


def test_only_one_side_is_listened_to_and_the_switch_stops_the_arm():
    async def go(s):
        ana = await s.phone()
        assert s.bridge.listening == "phones"
        reply = s.bridge.handle(Message("/move", (30, -65, 40)))
        assert reply.args[0] == "Ignored: listening to phones"
        assert s.bridge.handle(Message("/target", (2, -65, 40))) is None  # a stream gets no replies
        assert s.bridge.handle(Message("/workspace")).address == "/workspace"  # asking is fine
        assert s.mode == "idle"

        await ana.send("/move", 30, -65, 40)
        await until(lambda: s.mode == "move")
        assert (await s.window("listen_to", "laptop"))["ok"]
        assert s.mode == "paused"
        await ana.send("/move", 30, -65, 40)
        await until(lambda: ["Ignored: listening to this laptop"] in ana.got("/status"))
        assert s.mode == "paused"
        assert s.bridge.handle(Message("/move", (2, -65, 40))).args[0].startswith("Moving")
        await ana.send("/stop")  # stopping always works
        await until(lambda: s.bridge.gate.latched)

    run(go)


def test_the_laptop_can_stop_while_phones_drive_but_not_resume():
    async def go(s):
        s.bridge.handle(Message("/stop"))
        assert s.bridge.gate.latched
        assert s.bridge.handle(Message("/resume")).args[0].startswith("Ignored")
        assert s.bridge.gate.latched

    run(go)


# Letting phones in


def test_closing_stops_the_arm_and_opening_again_makes_a_new_room():
    async def go(s):
        ana, first = await s.phone(), s.room.name
        await ana.send("/move", 30, -65, 40)
        await until(lambda: s.mode == "move")
        await s.window("phones_close")
        assert s.mode == "paused" and s.room is None and s.bridge.listening == "laptop"
        assert not (await s.window("listen_to", "phones"))["ok"]
        assert "lost" not in s.bridge.gate.last_stop_reason
        await until(lambda: s.server.robot is None)
        await s.let_in()
        assert s.room.name != first

    run(go)


def test_the_window_shows_the_link_and_who_is_in_the_room():
    async def go(s):
        ana = await s.phone("Ana")
        info = s.servers.phones.info()
        assert info["link"] == f"https://me.github.io/remote/?{s.room.join_query()}"  # not the old room
        assert info["members"] == [{"id": ana.id, "name": "Ana", "driving": False, "asking": False}]
        assert not (await s.window("phones_page", "javascript:alert(1)"))["ok"]
        assert (await s.window("phones_page", "https://ben.github.io/x/?mode=2&room=a"))["ok"]
        assert s.servers.phones.info()["link"].startswith("https://ben.github.io/x/?mode=2&shareHost=")

    run(go)


def test_phones_start_closed():
    config = make_config_with_free_ports()
    bridge = Bridge(config, FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0)))
    phones = Phones(bridge, PhoneSettings("https://example.workers.dev"))
    assert phones.info() == {"open": False, "server": "https://example.workers.dev", "page": "", "page_local": False}
    assert bridge.listening == "laptop"
    assert page_address("") == ""


# Late messages


def test_late_is_judged_against_the_phones_own_quickest():
    a = Arrivals()
    assert [a.late(t, t + 5000.03) for t in (0, 0.05, 0.1)] == pytest.approx([0, 0, 0])
    assert a.late(0.15, 5000.75) == pytest.approx(0.57)  # held up on the way
    assert a.late(0.80, 5000.83) == pytest.approx(0)  # back to normal
    assert a.late(-7200.0, 5001.0) == 0  # the phone's clock was set back
    slow = Arrivals()  # a connection that got slower for good is judged by its new self in the end
    slow.late(0, 0.03)
    assert slow.late(1, 1.5) == pytest.approx(0.47)
    for t in range(2, 40):
        slow.late(t, t + 0.5)
    assert slow.late(40, 40.5) == 0


def test_a_burst_of_held_up_targets_does_not_move_the_arm():
    async def go(s):
        ana = await s.phone()
        await ana.hold([0, -65, 40], 0.5)
        await until(lambda: s.mode == "paused")
        accepted = s.bridge.follow.stats.accepted
        for i in range(12):  # a second of old targets, all at once
            await ana.target(0.3 * i, -65, 40, ago=1.0 - 0.05 * i)
        await until(lambda: s.room.late == 12)
        await asyncio.sleep(0.2)
        assert s.bridge.follow.stats.accepted == accepted
        assert s.x == pytest.approx(0, abs=0.1)
        await ana.hold(NEAR, 1.5)  # fresh ones work at once
        assert s.x == pytest.approx(2, abs=0.3)

    run(go)


def test_a_stream_without_times_is_refused():
    async def go(s):
        ana = await s.phone()
        await ana.send("/target", *NEAR)
        await until(lambda: any("Date.now()" in d[0] for d in ana.got("/status")))
        assert s.room.seat.driver is None

    run(go)


# Whose room it is


def test_the_rooms_name_is_made_from_a_key():
    assert owner_tag("k" * 43) == "33vffpuazf8cyi8r"  # the same pair is in p5-phone's and three-phone's tests
    name, key = new_room()
    assert name.partition(".")[2] == owner_tag(key)
    assert len(key) >= 43  # 256 random bits
    assert short_name("comet.33vffpuazf8cyi8r") == "comet-33vf"


def test_the_bridge_owns_its_room_and_keeps_the_key_to_itself(caplog):
    caplog.set_level("DEBUG")

    async def go(s):
        ana = await s.phone()
        assert s.room.proved and s.servers.phones.info()["proved"]
        assert ana.welcome["owner"] == s.server.owner == s.room._id
        await ana.hold(NEAR, 0.3)
        key = s.room._key
        assert key not in json.dumps([s.servers.phones.info(), s.bridge.snapshot(), ana.welcome, ana.heard], default=str)
        assert key not in caplog.text

    run(go)


def test_the_bridge_is_still_the_owner_after_a_lost_connection():
    async def go(s):
        name, first = s.room.name, s.room._id
        await s.server.drop_all()
        await until(lambda: not s.room.connected)
        assert not s.room.proved
        await until(lambda: s.room.connected)
        assert s.room.name == name and s.room.proved and s.room._id != first

    run(go)


def test_a_page_that_says_it_is_the_robot_is_only_another_member():
    async def go(s):
        fake = await Phone(s.session, s.room._url(), "fake").join(role="robot")
        await until(lambda: fake.id in s.room._phones)  # listed in the window like anyone else
        ana = await s.phone()
        assert ana.welcome["owner"] == s.room._id != fake.id

    run(go)


def test_phones_stay_out_when_the_server_does_not_accept_the_room():
    async def go():
        async with StandInServer(refuse=True) as server:
            bridge = Bridge(make_config_with_free_ports(), FakeDriver(pose=(0.0, -0.65, 0.4, 3.1416, 0.0, 0.0)))
            room = Room(bridge, server.url)
            room.start()
            await until(lambda: server.count >= 2)  # tried again, and refused again
            assert not room.connected and not room.proved
            await room.stop()

    asyncio.run(go())


def test_an_answer_goes_to_the_phone_it_is_for():
    async def go(s):
        ana = await s.phone("Ana")
        ben = await s.phone("Ben")
        await until(lambda: ben.got("/workspace"))
        assert len(ana.got("/workspace")) == 1  # its own, not another for each phone that joins
        await ana.send("/made/up")
        await ben.send("/made/up")  # the same words, so both must still be answered
        errors = lambda phone: [d for d in phone.got("/status") if d[0].startswith("Error")]  # noqa: E731
        await until(lambda: errors(ana) and errors(ben))
        assert len(errors(ana)) == len(errors(ben)) == 1
        await ana.send("/stop")  # everyone hears of a stop
        await until(lambda: any("Stopped" in d[0] for d in ben.got("/status")))

    run(go)


def test_an_older_server_still_works_and_is_not_taken_for_more():
    async def go(s):
        ana, ben = await s.phone("Ana"), await s.phone("Ben")
        assert not s.room.proved
        await ana.hold(NEAR, 1.5)
        assert s.x == pytest.approx(2, abs=0.3)
        await ana.send("/made/up")
        await until(lambda: ana.got("/status") and ben.got("/status"))  # it can only tell everyone
        await ben.send("/stop")
        await until(lambda: s.bridge.gate.latched)

    run(go, old=True)
