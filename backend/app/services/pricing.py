from dataclasses import dataclass

from app.core.config import settings


@dataclass(frozen=True)
class PriceBreakdown:
    subtotal: int
    service_fee: int
    delivery_fee: int
    tax: int
    total: int


def calculate_price(lines: list[tuple[int, int]]) -> PriceBreakdown:
    subtotal = sum(unit_price * quantity for unit_price, quantity in lines)
    service_fee = settings.service_fee_paise if lines else 0
    delivery_fee = settings.delivery_fee_paise if lines else 0
    # Authoritative storage remains paise; tax is rounded half-up to the nearest rupee.
    tax = ((subtotal * settings.tax_bps + 500_000) // 1_000_000) * 100
    return PriceBreakdown(subtotal, service_fee, delivery_fee, tax, subtotal + service_fee + delivery_fee + tax)
