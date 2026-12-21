from datetime import datetime, time
from zoneinfo import ZoneInfo

from app.models import Restaurant

INDIA_TZ = ZoneInfo("Asia/Kolkata")


def restaurant_is_available(restaurant: Restaurant, at: datetime | None = None) -> bool:
    if not restaurant.is_open:
        return False
    local = (at or datetime.now(INDIA_TZ)).astimezone(INDIA_TZ)
    start_text, end_text = restaurant.open_hours.split("-", 1)
    start = time.fromisoformat(start_text)
    end = time.fromisoformat(end_text)
    current = local.timetz().replace(tzinfo=None)
    if start <= end:
        return start <= current < end
    return current >= start or current < end

