"""Which member of a room drives. One at a time.

A member is anything that joined: usually a phone, but it can also be a page
that gathers what several phones send and drives with the result. So people
can move the arm together, and how they combine stays in their own page.
"""

from __future__ import annotations

import time
from typing import Callable

QUIET_S = 10.0  # someone else may take the seat after this long without a message


class Seat:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self.driver: str | None = None
        self.first_touch = True  # an empty seat goes to whoever sends first, else only the window gives it
        self.asking: list[str] = []
        self._given = False  # given at the window, so it is kept through quiet spells
        self._heard = 0.0

    def may_drive(self, member: str) -> bool:
        """Whether a driving message from this member counts. Takes the seat if it is free."""
        now = self._clock()
        if member != self.driver:
            free = self.driver is None or (not self._given and now - self._heard >= QUIET_S)
            if not (self.first_touch and free):
                return False
            self._sit(member, given=False)
        self._heard = now
        return True

    def ask(self, member: str) -> None:
        if member != self.driver and member not in self.asking:
            self.asking.append(member)

    def give(self, member: str) -> None:
        """From the window."""
        self._sit(member, given=True)

    def take_back(self) -> None:
        """From the window. After this only the window gives the seat, or the
        phone that had it would take it again with its next message."""
        self.driver = None
        self.first_touch = False

    def leave(self, member: str) -> None:
        """This member gave the seat up, or is gone."""
        if member in self.asking:
            self.asking.remove(member)
        if member == self.driver:
            self.driver = None

    def _sit(self, member: str, *, given: bool) -> None:
        self.driver, self._given, self._heard = member, given, self._clock()
        if member in self.asking:
            self.asking.remove(member)
