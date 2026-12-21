from math import asin, ceil, cos, radians, sin, sqrt

from app.core.config import settings


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    dlat = radians(lat2 - lat1)
    dlng = radians(lng2 - lng1)
    a = sin(dlat / 2) ** 2 + cos(radians(lat1)) * cos(radians(lat2)) * sin(dlng / 2) ** 2
    return 6371.0088 * 2 * asin(sqrt(a))


def delivery_eta_minutes(prep_minutes: int, distance_km: float | None) -> int:
    if distance_km is None:
        return prep_minutes
    return prep_minutes + ceil((distance_km / settings.travel_speed_kmph) * 60)

