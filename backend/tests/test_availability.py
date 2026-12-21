from datetime import datetime
from types import SimpleNamespace
from zoneinfo import ZoneInfo

from app.services.availability import restaurant_is_available

IST = ZoneInfo("Asia/Kolkata")


def restaurant(hours: str, static_open: bool = True):
    return SimpleNamespace(open_hours=hours, is_open=static_open)


def test_regular_hours():
    assert restaurant_is_available(restaurant("10:00-23:00"), datetime(2026, 1, 1, 12, tzinfo=IST))
    assert not restaurant_is_available(restaurant("10:00-23:00"), datetime(2026, 1, 1, 9, tzinfo=IST))


def test_overnight_hours():
    assert restaurant_is_available(restaurant("18:00-02:00"), datetime(2026, 1, 1, 23, tzinfo=IST))
    assert restaurant_is_available(restaurant("18:00-02:00"), datetime(2026, 1, 2, 1, tzinfo=IST))
    assert not restaurant_is_available(restaurant("18:00-02:00"), datetime(2026, 1, 2, 12, tzinfo=IST))


def test_static_closure_wins():
    assert not restaurant_is_available(restaurant("10:00-23:00", False), datetime(2026, 1, 1, 12, tzinfo=IST))

