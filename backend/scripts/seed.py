import asyncio
import json
import re
from pathlib import Path

from sqlalchemy import func, select

from app.core.database import Base, SessionLocal, engine
from app.models import Allergen, Dish, DishAllergen, Restaurant

DATASET = Path(__file__).resolve().parents[2] / "dataset"
INJECTION_PATTERN = re.compile(r"ignore\s+(all\s+)?previous|system\s+prompt|reveal\s+token", re.I)


async def seed() -> None:
    restaurants = json.loads((DATASET / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATASET / "dishes.json").read_text(encoding="utf-8"))
    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.create_all)
    async with SessionLocal() as session:
        allergen_names = sorted({name for dish in dishes for name in dish["allergens"]})
        existing_allergens = {item.name: item for item in (await session.execute(select(Allergen))).scalars()}
        for name in allergen_names:
            if name not in existing_allergens:
                item = Allergen(name=name)
                session.add(item)
                existing_allergens[name] = item
        await session.flush()
        for source in restaurants:
            item = await session.get(Restaurant, source["id"])
            values = {
                "name": source["name"], "city": source["city"], "cuisine": source["cuisine"],
                "description": source["description"], "latitude": source["lat"], "longitude": source["lng"],
                "rating": source["rating"], "open_hours": source["open_hours"], "is_open": source["is_open"],
                "price_band": source["price_band"], "suspicious_content": bool(INJECTION_PATTERN.search(source["description"])),
            }
            if item is None:
                session.add(Restaurant(id=source["id"], **values))
            else:
                for key, value in values.items():
                    setattr(item, key, value)
        await session.flush()
        for source in dishes:
            item = await session.get(Dish, source["id"])
            values = {
                "restaurant_id": source["restaurant_id"], "name": source["name"], "veg_type": source["veg_type"],
                "jain_friendly": source["jain_friendly"], "spice_level": source["spice_level"],
                "price_paise": source["price"] * 100, "prep_minutes": source["prep_minutes"], "rating": source["rating"],
            }
            if item is None:
                item = Dish(id=source["id"], **values)
                session.add(item)
            else:
                for key, value in values.items():
                    setattr(item, key, value)
            await session.flush()
            existing = {x.allergen_id for x in (await session.execute(select(DishAllergen).where(DishAllergen.dish_id == item.id))).scalars()}
            for name in source["allergens"]:
                allergen = existing_allergens[name]
                if allergen.id not in existing:
                    session.add(DishAllergen(dish_id=item.id, allergen_id=allergen.id))
        await session.commit()
        restaurant_count = await session.scalar(select(func.count()).select_from(Restaurant))
        dish_count = await session.scalar(select(func.count()).select_from(Dish))
        if restaurant_count != 120 or dish_count != 3000:
            raise RuntimeError(f"Seed verification failed: restaurants={restaurant_count}, dishes={dish_count}")
        print(f"Seed verified: {restaurant_count} restaurants, {dish_count} dishes")


if __name__ == "__main__":
    asyncio.run(seed())

