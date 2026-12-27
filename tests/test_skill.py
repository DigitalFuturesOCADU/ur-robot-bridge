"""The skill students install in their coding agent, and its checker."""

import asyncio
import importlib.util
import json
import re
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import aiohttp
import pytest

from .test_servers import Running, free_port

SKILL = Path(__file__).resolve().parents[1] / "skills" / "ur-robot-bridge"
SCRIPT = SKILL / "scripts" / "check_behaviour.py"


def load_checker():
    spec = importlib.util.spec_from_file_location("check_behaviour", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


checker = load_checker()


def status(**robot):
    """The parts of /status the checker reads, with the arm still."""
    return {
        "robot": {"fake": True, "target": "sim", **robot},
        "mode": "idle",
        "latched": False,
        "position": [0.0, -0.65, 0.4],
        "workspace": {"min": [-0.4, -0.9, 0.15], "max": [0.4, -0.4, 0.65]},
        "targets": {"accepted": 0, "moves": 0, "rejected": 0, "clamped": 0, "ignored": 0, "last_reject_reason": ""},
        "messages": {"received": 0, "errors": 0},
        "recent": [],
    }


class Answers:
    """A stand-in bridge that answers with each status in turn, then repeats the last."""

    def __init__(self, *statuses):
        statuses = list(statuses)
        self.requests = requests = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(self):
                requests.append((self.command, self.path))
                body = statuses.pop(0) if len(statuses) > 1 else statuses[0]
                self.send_response(200)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *args):
                pass

        self.server = HTTPServer(("127.0.0.1", 0), Handler)
        self.port = str(self.server.server_port)

    def __enter__(self):
        threading.Thread(target=self.server.serve_forever, daemon=True).start()
        return self

    def __exit__(self, *exc):
        self.server.shutdown()
        self.server.server_close()


# The files

def test_the_skill_has_a_name_and_description_agents_accept():
    text = (SKILL / "SKILL.md").read_text(encoding="utf-8")
    front = re.match(r"---\nname: (.+)\ndescription: (.+)\n---\n", text)
    assert front, "SKILL.md must open with a name and a description"
    assert front.group(1) == SKILL.name
    assert len(front.group(2)) <= 1024
    assert ": " not in front.group(2)  # YAML would read it as a new key


def test_the_skills_links_resolve():
    for link in re.findall(r"\]\(([^)]+)\)", (SKILL / "SKILL.md").read_text(encoding="utf-8")):
        assert (SKILL / link).is_file(), link
    assert SCRIPT.is_file()


def test_the_skill_holds_to_the_writing_rules():
    for path in SKILL.rglob("*"):
        if path.suffix in {".md", ".py"}:
            assert "—" not in path.read_text(encoding="utf-8"), path.name
    assert "not a safety system" in (SKILL / "SKILL.md").read_text(encoding="utf-8")


# Only the fake robot

@pytest.mark.parametrize("robot, named", [
    ({"fake": False, "target": "robot"}, "a real arm"),
    ({"fake": False, "target": "sim"}, "URSim"),
    ({"fake": None, "target": "robot"}, "a real arm"),  # an answer without the flag is not a yes
])
@pytest.mark.parametrize("args", [["--ready"], ["--seconds", "1"]])
def test_the_checker_refuses_anything_but_the_fake_robot(robot, named, args, capsys):
    with Answers(status(**robot)) as bridge:
        assert checker.main([*args, "--port", bridge.port]) == 2
    out = capsys.readouterr().out
    assert named in out and "Do not run the program" in out
    assert "Ready" not in out


def test_the_checker_stops_if_the_bridge_changes_to_a_real_arm(capsys):
    with Answers(status(), status(), status(fake=False, target="robot")) as bridge:
        assert checker.main(["--seconds", "5", "--port", bridge.port]) == 2
    assert "a real arm" in capsys.readouterr().out


def test_the_checker_only_ever_reads_the_status():
    with Answers(status()) as bridge:
        checker.main(["--seconds", "1", "--port", bridge.port])
    assert set(bridge.requests) == {("GET", "/status")}


def test_the_checker_says_when_no_bridge_answers(capsys):
    assert checker.main(["--ready", "--port", str(free_port())]) == 2
    assert "open UR Robot Bridge" in capsys.readouterr().out


def test_the_checker_says_when_something_else_answers(capsys):
    with Answers({"hello": "world"}) as other:
        assert checker.main(["--ready", "--port", other.port]) == 2
    assert "Something other than UR Robot Bridge" in capsys.readouterr().out


@pytest.mark.parametrize("sender_can_resume", [True, False])
def test_a_stopped_arm_is_not_ready(sender_can_resume, capsys):
    stopped = {**status(), "latched": True, "latch_reason": "Stop button", "sender_can_resume": sender_can_resume}
    with Answers(stopped) as bridge:
        assert checker.main(["--ready", "--port", bridge.port]) == 2
    out = capsys.readouterr().out
    assert "Stop button" in out
    assert ("in the program" in out) == sender_can_resume


# Against the bridge itself, with the fake robot

def check_while(send, seconds="3"):
    """Run the checker beside a sender. send(ws) runs until the check ends."""

    async def run():
        async with Running() as r:
            async with aiohttp.ClientSession() as session, session.ws_connect(r.ws_url) as ws:
                sending = asyncio.create_task(send(ws))
                await asyncio.sleep(0.3)
                port = str(r.config.ports.http)
                code = await asyncio.to_thread(checker.main, ["--seconds", seconds, "--port", port])
                sending.cancel()
                return code

    return asyncio.run(run())


async def stream(ws, point, rate=30):
    i = 0
    while True:
        await ws.send_json({"address": "/target", "args": point(i)})
        i += 1
        await asyncio.sleep(1 / rate)


def test_a_steady_stream_has_no_problems(capsys):
    code = check_while(lambda ws: stream(ws, lambda i: [min(i * 0.1, 20), -65, 40]))
    out = capsys.readouterr().out
    assert code == 0, out
    assert "No problems found on the fake robot" in out


def test_jumps_are_reported_with_the_reason(capsys):
    code = check_while(lambda ws: stream(ws, lambda i: [20 if i % 3 == 2 else 0, -65, 40]))
    out = capsys.readouterr().out
    assert code == 1
    assert "refused" in out and "step limit" in out


def test_targets_outside_the_box_are_worth_a_look(capsys):
    check_while(lambda ws: stream(ws, lambda i: [0, -65, 90]))
    out = capsys.readouterr().out
    assert "held to the edge of the box" in out.split("Worth a look:")[1]


def test_a_slow_stream_is_reported(capsys):
    code = check_while(lambda ws: stream(ws, lambda i: [min(i * 0.3, 20), -65, 40], rate=6))
    assert code == 1
    assert "The stream is slow" in capsys.readouterr().out


def test_the_report_gives_the_speed(capsys):
    check_while(lambda ws: stream(ws, lambda i: [min(i * 0.3, 30), -65, 40]))  # 9 cm/s
    speed = int(re.search(r"fastest was about (\d+) cm/s", capsys.readouterr().out).group(1))
    assert 7 <= speed <= 14  # it catches up a little faster than the target moves


@pytest.mark.parametrize("angles, turns", [([], False), ([30], True)])
def test_turning_the_tool_is_worth_a_look(angles, turns, capsys):
    check_while(lambda ws: stream(ws, lambda i: [min(i * 0.1, 20), -65, 40, *angles]))
    out = capsys.readouterr().out
    assert ("The tool turned: yaw" in out) == turns, out


def test_nothing_sent_is_a_problem(capsys):
    async def nothing(ws):
        await asyncio.sleep(60)

    assert check_while(nothing, seconds="1") == 1
    assert "Nothing reached the arm" in capsys.readouterr().out
