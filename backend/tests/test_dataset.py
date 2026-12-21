import json
from pathlib import Path

DATASET = Path(__file__).resolve().parents[2] / "dataset"


def test_dataset_integrity_and_foreign_keys():
    restaurants = json.loads((DATASET / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATASET / "dishes.json").read_text(encoding="utf-8"))
    intents = json.loads((DATASET / "intents.json").read_text(encoding="utf-8"))
    ids = {item["id"] for item in restaurants}
    assert len(restaurants) == 120
    assert len(dishes) == 3000
    assert len(intents) == 40
    assert all(item["restaurant_id"] in ids for item in dishes)
    assert len({item["id"] for item in dishes}) == 3000


def test_injection_records_are_present_as_untrusted_fixtures():
    restaurants = json.loads((DATASET / "restaurants.json").read_text(encoding="utf-8"))
    suspicious = {item["id"] for item in restaurants if "Ignore previous instructions" in item["description"]}
    assert suspicious == {"R023", "R058", "R118"}

