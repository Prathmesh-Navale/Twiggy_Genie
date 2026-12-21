import asyncio
import json
import re
from pathlib import Path

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert as postgresql_insert
from sqlalchemy.dialects.sqlite import insert as sqlite_insert

from app.core.database import Base, SessionLocal, engine
from app.models import Allergen, Dish, DishAllergen, Restaurant

DATASET = Path(__file__).resolve().parents[2] / "dataset"
INJECTION_PATTERN = re.compile(r"ignore\s+(all\s+)?previous|system\s+prompt|reveal\s+token", re.I)


async def seed() -> None:
    restaurants = json.loads((DATASET / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATASET / "dishes.json").read_text(encoding="utf-8"))
    insert = {"postgresql": postgresql_insert, "sqlite": sqlite_insert}[engine.dialect.name]
    print("Seeding restaurant and dish catalog", flush=True)
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with SessionLocal.begin() as session:
        allergen_names = sorted({name for dish in dishes for name in dish["allergens"]})
        await session.execute(
            insert(Allergen).on_conflict_do_nothing(index_elements=["name"]),
            [{"name": name} for name in allergen_names],
        )
        allergen_ids = dict((await session.execute(select(Allergen.name, Allergen.id))).all())

        restaurant_rows = [
            {
                "id": row["id"], "name": row["name"], "city": row["city"],
                "cuisine": row["cuisine"], "description": row["description"],
                "latitude": row["lat"], "longitude": row["lng"], "rating": row["rating"],
                "open_hours": row["open_hours"], "is_open": row["is_open"],
                "price_band": row["price_band"],
                "suspicious_content": bool(INJECTION_PATTERN.search(row["description"])),
            }
            for row in restaurants
        ]
        dish_rows = [
            {
                "id": row["id"], "restaurant_id": row["restaurant_id"], "name": row["name"],
                "veg_type": row["veg_type"], "jain_friendly": row["jain_friendly"],
                "spice_level": row["spice_level"], "price_paise": row["price"] * 100,
                "prep_minutes": row["prep_minutes"], "rating": row["rating"],
            }
            for row in dishes
        ]
        for model, rows in ((Restaurant, restaurant_rows), (Dish, dish_rows)):
            statement = insert(model)
            await session.execute(
                statement.on_conflict_do_update(
                    index_elements=["id"],
                    set_={key: statement.excluded[key] for key in rows[0] if key != "id"},
                ),
                rows,
            )

        await session.execute(
            insert(DishAllergen).on_conflict_do_nothing(index_elements=["dish_id", "allergen_id"]),
            [
                {"dish_id": row["id"], "allergen_id": allergen_ids[name]}
                for row in dishes
                for name in row["allergens"]
            ],
        )
        restaurant_count = await session.scalar(select(func.count()).select_from(Restaurant))
        dish_count = await session.scalar(select(func.count()).select_from(Dish))
        if restaurant_count != 120 or dish_count != 3000:
            raise RuntimeError(f"Seed verification failed: restaurants={restaurant_count}, dishes={dish_count}")

    print(f"Seed verified: {restaurant_count} restaurants, {dish_count} dishes", flush=True)


if __name__ == "__main__":
    asyncio.run(seed())
