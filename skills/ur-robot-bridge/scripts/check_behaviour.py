#!/usr/bin/env python3
"""Watch UR Robot Bridge while a program drives the fake robot, and report.

    python3 check_behaviour.py --ready         # is the fake robot open and ready?
    python3 check_behaviour.py                 # watch for 20 seconds
    python3 check_behaviour.py --seconds 40

It only reads the bridge's status, and never sends a message, so it cannot move
or stop anything. It works only with the fake robot. With URSim or a real arm it
refuses, because an agent should not be running a program there by itself.

A good report means the bridge accepted the motion. It says nothing about
whether the motion is a good idea next to people. That needs a person watching.

Exit codes: 0 no problems, 1 problems found, 2 could not check.

Needs Python 3.9 or later and nothing else.
"""

from __future__ import annotations

import argparse
import json
import math
import sys
import time
import urllib.error
import urllib.request

POLL_S = 0.1          # ten times a second, as the bridge's own window does
MOVING_MODES = {"move", "approach", "follow", "clip"}
STILL_CM = 1.0        # less travel than this counts as not moving
SPEED_WINDOW_S = 0.5  # speed is taken over this long, since single reads are uneven
TURN_NOTE_DEG = 5.0   # turning more than this is pointed out, since it is often not meant
MIN_RATE = 20         # targets a second the bridge asks for
MAX_RATE = 60


class CannotCheck(Exception):
    """The check could not run, with the reason in words."""


def read_status(port: int) -> dict:
    url = f"http://127.0.0.1:{port}/status"
    # No proxy: the bridge is on this computer.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(url, timeout=2) as reply:
            status = json.load(reply)
    except (urllib.error.URLError, OSError):
        raise CannotCheck("No answer from the bridge. Ask the student to open UR Robot Bridge, then try again.") from None
    except ValueError:
        raise CannotCheck(f"Something other than UR Robot Bridge answered on port {port}.") from None
    if not isinstance(status, dict) or "robot" not in status or "targets" not in status:
        raise CannotCheck(f"Something other than UR Robot Bridge answered on port {port}.")
    return status


def require_fake(status: dict) -> None:
    """Raise unless the bridge says, in so many words, that it runs the fake robot."""
    robot = status["robot"]
    if robot.get("fake") is not True:
        what = "a real arm" if robot.get("target") == "robot" else "URSim"
        raise CannotCheck(
            f"The bridge is set to {what}, not the fake robot. Do not run the program. "
            "A person runs it there, with Drive in their hands."
        )


def problems_before(status: dict) -> str | None:
    if status.get("latched"):
        where = "with Resume in the program or in the bridge's window" if status.get("sender_can_resume") else "with Resume in the bridge's window"
        return f"The arm is stopped: {status.get('latch_reason')}. The student clears it {where}."
    return None


def cm(point) -> tuple:
    return tuple(100 * v for v in point)


def show(point) -> str:
    return ", ".join(f"{v:.1f}" for v in point)


class Watch:
    """Collects status reports. Kept apart from the network so it can be tested."""

    def __init__(self, first: dict) -> None:
        self.first = self.last = first
        self.positions: list[tuple] = []
        self.times: list[float] = []
        self.angles: list[tuple] = []
        self.clock = 0.0
        self.moving_s = 0.0
        self.streaming_s = 0.0
        self.pauses = 0
        self.reasons: dict[str, int] = {}
        self.error_text: str | None = None
        self.stopped: str | None = None
        self._add_position(first)

    def _add_position(self, status: dict) -> None:
        if status.get("position"):
            self.positions.append(cm(status["position"]))
            self.times.append(self.clock)
        if status.get("angles"):
            self.angles.append(tuple(math.degrees(a) for a in status["angles"]))

    def add(self, status: dict, dt: float) -> None:
        self.clock += dt
        before, now = self.last["targets"], status["targets"]
        rejected = now["rejected"] - before["rejected"]
        if rejected > 0:
            reason = now.get("last_reject_reason") or "no reason given"
            self.reasons[reason] = self.reasons.get(reason, 0) + rejected
        if status["messages"]["errors"] > self.last["messages"]["errors"]:
            # In a fast stream the list may already have moved on, so this can find nothing.
            found = [r["result"] for r in status.get("recent", []) if str(r.get("result", "")).startswith("Error")]
            self.error_text = found[0] if found else self.error_text
        if status["mode"] in MOVING_MODES:
            self.moving_s += dt
        if now["accepted"] + now["rejected"] > before["accepted"] + before["rejected"]:
            self.streaming_s += dt
        if status["mode"] == "paused" and self.last["mode"] != "paused":
            self.pauses += 1
        if status.get("latched") and self.stopped is None:
            self.stopped = status.get("latch_reason") or "no reason given"
        self._add_position(status)
        self.last = status

    def count(self, name: str) -> int:
        return self.last["targets"][name] - self.first["targets"][name]

    @property
    def errors(self) -> int:
        return self.last["messages"]["errors"] - self.first["messages"]["errors"]

    def travel(self) -> float:
        return sum(math.dist(a, b) for a, b in zip(self.positions, self.positions[1:]))

    def fastest(self) -> float:
        """The highest tool speed in cm/s, over SPEED_WINDOW_S at a time."""
        best, start = 0.0, 0
        for end, t in enumerate(self.times):
            while start + 1 < end and t - self.times[start + 1] >= SPEED_WINDOW_S:
                start += 1
            took = t - self.times[start]
            if took >= SPEED_WINDOW_S:
                path = self.positions[start:end + 1]
                best = max(best, sum(math.dist(a, b) for a, b in zip(path, path[1:])) / took)
        return best

    def turned(self) -> list[tuple[str, float, float]]:
        """The range of each tool angle, in degrees."""
        names = ("yaw", "tilt_x", "tilt_y")
        return [(n, min(a[i] for a in self.angles), max(a[i] for a in self.angles))
                for i, n in enumerate(names)] if self.angles else []

    def report(self, seconds: float) -> tuple[list[str], list[str], list[str]]:
        """What was seen, what is wrong, and what is worth a look."""
        accepted, moves = self.count("accepted"), self.count("moves")
        rejected, clamped, ignored = self.count("rejected"), self.count("clamped"), self.count("ignored")
        travel = self.travel()
        seen, problems, notes = [], [], []

        seen.append(f"Watched for {seconds:.0f} s. The arm was moving for {self.moving_s:.0f} s of it.")
        seen.append(f"Accepted: {accepted} streamed targets, {moves} single moves.")
        if self.positions:
            low = [min(p[i] for p in self.positions) for i in range(3)]
            high = [max(p[i] for p in self.positions) for i in range(3)]
            ranges = ", ".join(f"{axis} {a:.1f} to {b:.1f}" for axis, a, b in zip("xyz", low, high))
            seen.append(f"The tool travelled {travel:.0f} cm. It covered {ranges} cm.")
            seen.append(f"Its fastest was about {self.fastest():.0f} cm/s.")
        box = self.last.get("workspace")
        if box:
            seen.append(f"The box runs from [{show(cm(box['min']))}] to [{show(cm(box['max']))}] cm.")

        if self.stopped is not None:
            problems.append(f"The arm stopped: {self.stopped}.")
        if rejected:
            # The reason carries the numbers of one target, so there can be many. The commonest few are enough.
            common = sorted(self.reasons.items(), key=lambda item: -item[1])[:3]
            problems.append(f"{rejected} refused. For example: " + "; ".join(reason for reason, _ in common) + ".")
        if self.errors:
            more = f"For example: {self.error_text}" if self.error_text else "Its /status replies to the program say why."
            problems.append(f"{self.errors} messages the bridge could not read. {more}")
        if ignored:
            problems.append(f"{ignored} messages ignored, because the arm was stopped or something else had it.")

        rate = accepted / self.streaming_s if self.streaming_s >= 2 else None
        if rate is not None:
            seen.append(f"While streaming, about {rate:.0f} targets a second were accepted.")
            # The margins allow for reading the count only ten times a second.
            if rate + rejected / self.streaming_s < MIN_RATE * 0.8:
                problems.append(f"The stream is slow. Send {MIN_RATE} to {MAX_RATE} targets a second.")
            elif rate > MAX_RATE * 1.2:
                problems.append(f"The stream is faster than it needs to be. Send {MIN_RATE} to {MAX_RATE} targets a second.")

        if not (accepted or moves or rejected or ignored or self.errors) and travel < STILL_CM:
            problems.append("Nothing reached the arm. Was the program running, with Drive on?")
        elif travel < STILL_CM and not self.stopped:
            problems.append("The arm hardly moved.")

        turned = [f"{name} went from {low:.0f}° to {high:.0f}°" for name, low, high in self.turned()
                  if high - low > TURN_NOTE_DEG]
        if turned:
            notes.append(f"The tool turned: {', '.join(turned)}. A point sent without angles turns it back to its "
                         "resting angle. To keep the angle it has, send the angles from /state with every point.")
        if clamped:
            total = max(1, accepted + moves)
            notes.append(f"{clamped} of {total} were held to the edge of the box or to the angle limits. "
                         "Map the input into the box the bridge reports, unless resting on the edge is intended.")
        if self.pauses:
            notes.append(f"The arm paused {self.pauses} time{'s' if self.pauses > 1 else ''}, because targets stopped "
                         "arriving. Fine if it is meant to wait, or if the program ended. Otherwise look for gaps in sending.")
        return seen, problems, notes


def watch(port: int, seconds: float) -> tuple[Watch, float]:
    status = read_status(port)
    require_fake(status)
    blocked = problems_before(status)
    if blocked:
        raise CannotCheck(blocked)
    seen = Watch(status)
    start = last = time.monotonic()
    while last - start < seconds:
        time.sleep(POLL_S)
        try:
            status = read_status(port)
        except CannotCheck:
            raise CannotCheck("The bridge closed during the check.") from None
        require_fake(status)  # it may have been closed and opened again on something else
        now = time.monotonic()
        seen.add(status, now - last)
        last = now
    return seen, last - start


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Watch UR Robot Bridge while a program drives the fake robot, and report.")
    parser.add_argument("--ready", action="store_true", help="only check that the fake robot is open and ready")
    parser.add_argument("--seconds", type=float, default=20, help="how long to watch (default 20)")
    parser.add_argument("--port", type=int, default=8765, help="the bridge's HTTP port (default 8765)")
    args = parser.parse_args(argv)
    if not 1 <= args.seconds <= 600:
        parser.error("--seconds must be from 1 to 600")

    try:
        if args.ready:
            status = read_status(args.port)
            require_fake(status)
            blocked = problems_before(status)
            if blocked:
                raise CannotCheck(blocked)
            box = status["workspace"]
            print("Ready. The bridge is running the fake robot.")
            print(f"Box: [{show(cm(box['min']))}] to [{show(cm(box['max']))}] cm.")
            if status.get("position"):
                print(f"Tool: [{show(cm(status['position']))}] cm.")
            return 0
        print(f"Watching the fake robot for {args.seconds:.0f} s...", flush=True)
        seen, seconds = watch(args.port, args.seconds)
    except CannotCheck as e:
        print(f"Cannot check: {e}")
        return 2
    except KeyboardInterrupt:
        print("Check cancelled.")
        return 2

    lines, problems, notes = seen.report(seconds)
    print("\n".join(lines))
    for title, items in (("Problems", problems), ("Worth a look", notes)):
        if items:
            print(f"\n{title}:")
            print("\n".join(f"- {item}" for item in items))
    if not problems:
        print("\nNo problems found on the fake robot. It does not cover reach, joint limits, or how it feels to stand near the arm.")
    return 1 if problems else 0


if __name__ == "__main__":
    sys.exit(main())
