"""The status window's page and control endpoints, and --status and --stop."""

import asyncio

import aiohttp
import pytest

from ur_robot_bridge import instance
from ur_robot_bridge.servers import CONTROL_HEADER, Servers, control_allowed
from ur_robot_bridge.window_api import WindowApi

from .test_servers import Running

CONTROL = {CONTROL_HEADER: "1"}


def url(r, path):
    return f"http://127.0.0.1:{r.config.ports.http}{path}"


def test_control_rules():
    assert control_allowed(None, "1", 8765)
    assert control_allowed("http://127.0.0.1:8765", "1", 8765)
    assert control_allowed("http://localhost:8765", "1", 8765)
    assert not control_allowed(None, None, 8765)  # header missing
    assert not control_allowed("http://localhost:8000", "1", 8765)  # a student's page
    assert not control_allowed("https://editor.p5js.org", "1", 8765)
    assert not control_allowed("null", "1", 8765)


def test_page_and_assets_are_served():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            async with s.get(url(r, "/")) as resp:
                assert resp.status == 200
                assert "Stop" in await resp.text()
            for asset in ("/ui/app.js", "/ui/app.css"):
                async with s.get(url(r, asset)) as resp:
                    assert resp.status == 200
                    assert resp.headers["Cache-Control"] == "no-cache"

    asyncio.run(go())


def test_status_has_what_the_window_shows():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            async with s.get(url(r, "/status")) as resp:
                snap = await resp.json()
        assert snap["status_text"] == "Idle, waiting for targets"
        assert snap["robot"]["fake"] is True
        assert snap["workspace"]["max"][2] == pytest.approx(0.65)
        assert snap["server"]["websocket_clients"] == 0
        assert set(snap["filter"]) == {"min_cutoff", "beta", "d_cutoff"}

    asyncio.run(go())


def test_stop_and_resume_buttons():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            async with s.post(url(r, "/api/stop"), headers=CONTROL) as resp:
                assert (await resp.json())["ok"]
            assert r.bridge.gate.latched
            assert r.bridge.gate.latch_reason == "Stop button"
            # Resume is not on HTTP, whatever headers a program sends.
            for headers in (CONTROL, {**CONTROL, "Origin": url(r, "")}):
                async with s.post(url(r, "/api/resume"), headers=headers) as resp:
                    assert resp.status in (404, 405)
            assert r.bridge.gate.latched
            # The window resumes through pywebview's js_api.
            assert WindowApi(r.bridge).resume() == {"ok": True, "status": "Resumed"}
            assert not r.bridge.gate.latched

    asyncio.run(go())


def test_control_from_a_student_page_is_refused():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            headers = {**CONTROL, "Origin": "http://localhost:8000"}
            paths = ("/api/stop", "/api/filter", "/api/shutdown", "/api/clip/record",
                     "/api/clip/save", "/api/clip/discard", "/api/clip/pose", "/api/clip/play", "/api/clip/stop")
            for path in paths:
                async with s.post(url(r, path), headers=headers, json={}) as resp:
                    assert resp.status == 403
            async with s.post(url(r, "/api/shutdown")) as resp:  # no header
                assert resp.status == 403
            assert not r.bridge.gate.latched

    asyncio.run(go())


def test_filter_can_be_tuned_within_range():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            async with s.post(url(r, "/api/filter"), headers=CONTROL, json={"min_cutoff": 2.5, "beta": 0.1}) as resp:
                assert (await resp.json())["ok"]
            assert r.bridge.follow.filter.settings[:2] == (2.5, 0.1)
            for bad in ({"min_cutoff": 0, "beta": 0.1}, {"min_cutoff": 1, "beta": -1}, {"min_cutoff": "x", "beta": 1}, {"beta": 1}):
                async with s.post(url(r, "/api/filter"), headers=CONTROL, json=bad) as resp:
                    assert resp.status == 400
            assert r.bridge.follow.filter.settings[:2] == (2.5, 0.1)

    asyncio.run(go())


def test_shutdown_stops_first_then_asks_to_exit():
    async def go():
        exited = asyncio.Event()
        async with Running() as r, aiohttp.ClientSession() as s:
            await r.servers.stop()
            r.servers = Servers(r.bridge, r.config, on_exit=exited.set)
            await r.servers.start()
            async with s.post(url(r, "/api/shutdown"), headers=CONTROL) as resp:
                assert (await resp.json())["ok"]
            await asyncio.wait_for(exited.wait(), 2)
            assert r.bridge.gate.latched
            assert r.bridge.gate.latch_reason == "Bridge shutting down"

    asyncio.run(go())


def test_command_line_status_and_stop_find_the_running_bridge():
    async def go():
        exited = asyncio.Event()
        async with Running() as r:
            await r.servers.stop()

            def on_exit():
                exited.set()
                asyncio.get_running_loop().create_task(r.servers.stop())

            r.servers = Servers(r.bridge, r.config, on_exit=on_exit)
            await r.servers.start()
            port = r.config.ports.http
            status = await asyncio.to_thread(instance.running_status, port)
            assert status is not None
            assert "Bridge running for arm-a (fake robot)" in instance.describe(status)
            assert await asyncio.to_thread(instance.request_shutdown, port, 5.0)
            assert exited.is_set()
            assert await asyncio.to_thread(instance.running_status, port) is None

    asyncio.run(go())


def test_no_bridge_reports_none():
    from .test_servers import free_port

    assert instance.running_status(free_port()) is None


def test_clip_buttons_record_save_and_play():
    async def go():
        async with Running() as r, aiohttp.ClientSession() as s:
            async def post(path, body=None):
                async with s.post(url(r, path), headers=CONTROL, json=body or {}) as resp:
                    return resp.status, await resp.json()

            status, body = await post("/api/clip/pose", {"name": "home"})
            assert body == {"ok": True, "status": 'Saved pose "home"'}
            status, body = await post("/api/clip/pose", {"name": "home"})
            assert not body["ok"] and "Replace" in body["status"]
            status, body = await post("/api/clip/record", {"name": "../x", "freedrive": True})
            assert not body["ok"] and "Names use" in body["status"]
            status, body = await post("/api/clip/record", {"name": "wave", "freedrive": True})
            assert body["ok"] and r.bridge.gate.freedrive_on
            snap = r.bridge.snapshot()
            assert snap["mode"] == "record" and snap["clips"]["recording"]["name"] == "wave"
            status, body = await post("/api/clip/discard")
            assert body == {"ok": True, "status": "Recording discarded"}
            assert not r.bridge.gate.freedrive_on
            status, body = await post("/api/clip/play", {"name": "home", "speed": "fast"})
            assert status == 400
            status, body = await post("/api/clip/play", {"name": "home", "speed": 0.5})
            assert body == {"ok": True, "status": 'Getting ready to play "home"'}
            status, body = await post("/api/clip/stop")
            assert body["ok"]
            snap = r.bridge.snapshot()
            assert [c["name"] for c in snap["clips"]["saved"]] == ["home"]

    asyncio.run(go())


def test_the_window_api_exposes_only_what_needs_a_person_at_the_window():
    from .test_bridge import make_bridge

    bridge, driver, clock = make_bridge()
    api = WindowApi(bridge)
    public = [n for n in dir(api) if not n.startswith("_")]
    assert public == [  # pywebview exposes public names only
        "full_working_area", "listen_to",
        "phones_close", "phones_first_touch", "phones_give", "phones_open", "phones_page", "phones_take_back",
        "resume", "set_working_area",
    ]  # fmt: skip
    assert not api.phones_open()["ok"] and not api.listen_to("phones")["ok"]  # started without phones
    bridge.stop("Stop button")
    assert api.resume() == {"ok": True, "status": "Resumed"}
    driver.trigger_protective_stop()
    bridge.tick()
    reply = api.resume()
    assert not reply["ok"] and reply["status"].startswith("Cannot resume")
