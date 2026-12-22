from dataclasses import dataclass

from app.models import Diet, Dish


class GuardrailError(ValueError):
    def __init__(self, code: str, message: str):
        self.code = code
        super().__init__(message)


@dataclass(frozen=True)
class GuardrailService:
    aliases = {
        "peanuts": "peanut",
        "groundnut": "peanut",
        "groundnuts": "peanut",
        "nuts": "tree_nut",
        "tree nuts": "tree_nut",
        "treenut": "tree_nut",
        "milk": "dairy",
        "lactose": "dairy",
        "wheat": "gluten",
        "prawns": "shellfish",
        "shrimp": "shellfish",
        "eggs": "egg",
        "moongfali": "peanut",
        "moongphali": "peanut",
        "mungfali": "peanut",
        "mungphali": "peanut",
        "doodh": "dairy",
        "gehu": "gluten",
        "gehun": "gluten",
        "anda": "egg",
        "ande": "egg",
        "til": "sesame",
        "prawn": "shellfish",
        "tree_nuts": "tree_nut",
        "treenuts": "tree_nut",
        "cashew": "tree_nut",
        "cashews": "tree_nut",
        "almond": "tree_nut",
        "almonds": "tree_nut",
        "badam": "tree_nut",
        "kaju": "tree_nut",
    }

    @classmethod
    def normalize_allergen(cls, value: str) -> str:
        normalized = value.strip().lower().replace("-", "_")
        return cls.aliases.get(normalized, normalized.replace(" ", "_"))

    @classmethod
    def normalize_allergens(cls, values: list[str]) -> set[str]:
        return {cls.normalize_allergen(value) for value in values if value.strip()}

    @staticmethod
    def diet_compatible(diet: Diet | str, dish: Dish) -> bool:
        value = diet.value if isinstance(diet, Diet) else diet
        if value == "jain":
            return dish.veg_type == "veg" and dish.jain_friendly
        if value == "veg":
            return dish.veg_type == "veg"
        if value == "eggetarian":
            return dish.veg_type in {"veg", "egg"}
        return dish.veg_type in {"veg", "egg", "nonveg"}

    @classmethod
    def validate_dish(cls, dish: Dish, diet: Diet | str, blocked_allergens: set[str]) -> None:
        if not cls.diet_compatible(diet, dish):
            raise GuardrailError("DIETARY_CONFLICT", "Dish is incompatible with the dietary profile")
        dish_allergens = {cls.normalize_allergen(item.allergen.name) for item in dish.allergens}
        conflicts = sorted(dish_allergens & blocked_allergens)
        if conflicts:
            raise GuardrailError("ALLERGEN_CONFLICT", f"Dish contains blocked allergen(s): {', '.join(conflicts)}")

    @staticmethod
    def validate_budget(total_paise: int, hard_budget_paise: int | None) -> None:
        if hard_budget_paise is not None and total_paise > hard_budget_paise:
            raise GuardrailError("BUDGET_EXCEEDED", "Authoritative cart total exceeds the explicit budget")

