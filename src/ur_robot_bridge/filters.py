"""Target smoothing with the One Euro filter (Casiez, Roussel and Vogel, 2012).

Each output is a weighted average of the new sample and the previous output, so
filtered targets stay inside any convex region, such as the workspace box, that
holds the raw targets.
"""

from __future__ import annotations

import math

from .vec import Vec3

MIN_DT = 1e-4


def _alpha(cutoff: float, dt: float) -> float:
    tau = 1.0 / (2.0 * math.pi * cutoff)
    return 1.0 / (1.0 + tau / dt)


class OneEuro:
    """One Euro filter for a single value. Times are in seconds."""

    def __init__(self, min_cutoff: float, beta: float, d_cutoff: float) -> None:
        self.min_cutoff = min_cutoff
        self.beta = beta
        self.d_cutoff = d_cutoff
        self.reset()

    def reset(self) -> None:
        self._x: float | None = None
        self._dx = 0.0
        self._t = 0.0

    def __call__(self, x: float, t: float) -> float:
        if self._x is None:
            self._x, self._dx, self._t = x, 0.0, t
            return x
        dt = max(t - self._t, MIN_DT)
        dx = (x - self._x) / dt
        a_d = _alpha(self.d_cutoff, dt)
        self._dx = a_d * dx + (1.0 - a_d) * self._dx
        cutoff = self.min_cutoff + self.beta * abs(self._dx)
        a = _alpha(cutoff, dt)
        self._x = a * x + (1.0 - a) * self._x
        self._t = t
        return self._x


class OneEuro3:
    """One Euro filter applied to each axis of a position."""

    def __init__(self, min_cutoff: float, beta: float, d_cutoff: float) -> None:
        self._axes = [OneEuro(min_cutoff, beta, d_cutoff) for _ in range(3)]

    @property
    def settings(self) -> tuple[float, float, float]:
        a = self._axes[0]
        return (a.min_cutoff, a.beta, a.d_cutoff)

    def tune(self, min_cutoff: float, beta: float) -> None:
        """Change the filter while it runs. Its state is kept, so there is no jump."""
        for f in self._axes:
            f.min_cutoff = min_cutoff
            f.beta = beta

    def reset(self) -> None:
        for f in self._axes:
            f.reset()

    def __call__(self, p: Vec3, t: float) -> Vec3:
        return (self._axes[0](p[0], t), self._axes[1](p[1], t), self._axes[2](p[2], t))
