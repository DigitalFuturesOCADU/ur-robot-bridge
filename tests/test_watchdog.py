import pytest

from ur_robot_bridge.watchdog import Watchdog


def test_not_armed_until_fed():
    w = Watchdog(0.25)
    assert not w.armed
    assert not w.expired(100.0)


def test_expires_after_timeout():
    w = Watchdog(0.25)
    w.feed(10.0)
    assert not w.expired(10.25)
    assert w.expired(10.26)


def test_feeding_resets_and_disarm_clears():
    w = Watchdog(0.25)
    w.feed(10.0)
    w.feed(10.2)
    assert not w.expired(10.4)
    w.disarm()
    assert not w.expired(20.0)


def test_timeout_must_be_positive():
    with pytest.raises(ValueError):
        Watchdog(0)
