from types import SimpleNamespace

import pytest

from app.guardrails import GuardrailError, GuardrailService
from app.models import Diet
from app.services.eta import delivery_eta_minutes, haversine_km
from app.services.pricing import calculate_price


def dish(veg_type="veg", jain=False, allergens=()):
    return SimpleNamespace(
        veg_type=veg_type,
        jain_friendly=jain,
        allergens=[SimpleNamespace(allergen=SimpleNamespace(name=value)) for value in allergens],
    )


@pytest.mark.parametrize(
    ("diet", "veg_type", "jain", "allowed"),
    [
        (Diet.VEG, "veg", False, True),
        (Diet.VEG, "egg", False, False),
        (Diet.JAIN, "veg", True, True),
        (Diet.JAIN, "veg", False, False),
        (Diet.EGGETARIAN, "egg", False, True),
        (Diet.EGGETARIAN, "nonveg", False, False),
        (Diet.NONVEG, "nonveg", False, True),
    ],
)
def test_diet_matrix(diet, veg_type, jain, allowed):
    assert GuardrailService.diet_compatible(diet, dish(veg_type, jain)) is allowed


def test_allergen_alias_is_enforced():
    with pytest.raises(GuardrailError, match="peanut") as exc:
        GuardrailService.validate_dish(dish(allergens=["peanut"]), Diet.VEG, GuardrailService.normalize_allergens(["groundnuts"]))
    assert exc.value.code == "ALLERGEN_CONFLICT"


def test_budget_is_authoritative():
    with pytest.raises(GuardrailError) as exc:
        GuardrailService.validate_budget(30_001, 30_000)
    assert exc.value.code == "BUDGET_EXCEEDED"


def test_integer_paise_pricing():
    result = calculate_price([(34_300, 2)])
    assert result.subtotal == 68_600
    assert result.total == result.subtotal + result.service_fee + result.delivery_fee + result.tax
    assert all(isinstance(value, int) for value in result.__dict__.values())


def test_haversine_and_eta():
    distance = haversine_km(18.5204, 73.8567, 18.5304, 73.8667)
    assert 1 < distance < 2
    assert delivery_eta_minutes(20, distance) > 20

