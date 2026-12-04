import random

import pytest

from ur_robot_bridge.filters import OneEuro, OneEuro3
from ur_robot_bridge.limits import Workspace


def test_first_sample_passes_through():
    f = OneEuro(1.0, 0.5, 1.0)
    assert f(0.3, 0.0) == 0.3


def test_converges_to_a_constant_input():
    f = OneEuro(1.0, 0.5, 1.0)
    f(0.0, 0.0)
    out = 0.0
    for i in range(1, 600):
        out = f(1.0, i / 60)
    assert out == pytest.approx(1.0, abs=1e-6)


def test_smooths_a_step():
    f = OneEuro(1.0, 0.0, 1.0)
    f(0.0, 0.0)
    assert 0.0 < f(1.0, 1 / 60) < 0.2


def test_repeated_timestamps_do_not_divide_by_zero():
    f = OneEuro(1.0, 0.5, 1.0)
    f(0.0, 1.0)
    assert 0.0 <= f(1.0, 1.0) <= 1.0


def test_output_stays_inside_the_box():
    box = Workspace((-0.4, -0.9, 0.15), (0.4, -0.4, 0.8))
    f = OneEuro3(1.0, 5.0, 1.0)
    rng = random.Random(1)
    t = 0.0
    for _ in range(2000):
        t += rng.uniform(0.001, 0.1)
        p, _ = box.clamp((rng.uniform(-2, 2), rng.uniform(-2, 2), rng.uniform(-2, 2)))
        assert box.contains(f(p, t), tol=1e-12)
