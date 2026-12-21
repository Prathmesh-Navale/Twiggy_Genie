import re
import time
from typing import Any, TypedDict
from uuid import UUID

from langgraph.graph import END, START, StateGraph

from app.core.database import SessionLocal
from app.schemas import SearchFilters
from app.services import commerce


class GenieState(TypedDict, total=False):
    user_id: UUID
    message: str
    filters: dict[str, Any]
    clarify: bool
    recommendations: list[dict[str, Any]]
    response: str
    trace: list[dict[str, Any]]


async def understand(state: GenieState) -> GenieState:
    started = time.perf_counter()
    text = state["message"].lower()
    vague = text.strip() in {"something nice", "food", "anything", "make it two"}
    filters: dict[str, Any] = {"limit": 5}
    budget_match = re.search(r"(?:under|within|andar)\s*(?:₹|rs\.?\s*)?(\d+)", text)
    if not budget_match:
        budget_match = re.search(r"(?:₹|rs\.?\s*)(\d+)\s*(?:ke\s*)?(?:andar|under)", text)
    if budget_match:
        filters["max_price"] = int(budget_match.group(1))
    if any(word in text for word in ("spicy", "teekha", "masaledar")):
        filters["spice_level"] = 3
    if "jain" in text:
        filters["dietary_preference"] = "jain"
    for source, cuisine in {
        "chinese": "Chinese", "biryani": "Biryani", "dessert": "Desserts",
        "south indian": "South Indian", "north indian": "North Indian",
    }.items():
        if source in text:
            filters["cuisine"] = cuisine
    allergens = []
    for name in ("peanut", "dairy", "gluten", "soy", "egg", "shellfish", "tree nut"):
        if name in text and any(marker in text for marker in ("no ", "without", "nahi", "allergic")):
            allergens.append(name)
    filters["allergens"] = allergens
    trace = [{
        "name": "Understanding request", "status": "completed",
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        "summary": "Extracted only explicit constraints",
    }]
    return {**state, "filters": filters, "clarify": vague, "trace": trace}


def route_after_understand(state: GenieState) -> str:
    return "clarify" if state.get("clarify") else "search"


async def clarify(state: GenieState) -> GenieState:
    return {
        **state,
        "response": "What kind of food, budget, or spice level would you prefer? One detail is enough.",
        "recommendations": [],
    }


async def search(state: GenieState) -> GenieState:
    started = time.perf_counter()
    async with SessionLocal() as session:
        results = await commerce.search_restaurants(
            session,
            state["user_id"],
            SearchFilters.model_validate(state["filters"]),
        )
    trace = [*state["trace"], {
        "name": "Searching safe menus", "status": "completed",
        "duration_ms": round((time.perf_counter() - started) * 1000, 2),
        "summary": f"Found {sum(len(r.matching_dishes) for r in results)} compatible dishes",
    }]
    if not results:
        response = (
            "I couldn't find an exact safe match. I kept your dietary and allergen rules intact. "
            "Would you like to adjust cuisine, price, spice, or ETA?"
        )
    else:
        best = results[0].matching_dishes[0]
        response = (
            f"My best verified match is {best.name} from {results[0].name} at ₹{best.price}. "
            "Review the options below; adding one will still run the server-side safety checks."
        )
    return {
        **state,
        "recommendations": [result.model_dump(mode="json") for result in results],
        "response": response,
        "trace": trace,
    }


builder = StateGraph(GenieState)
builder.add_node("understand", understand)
builder.add_node("clarify", clarify)
builder.add_node("search", search)
builder.add_edge(START, "understand")
builder.add_conditional_edges("understand", route_after_understand)
builder.add_edge("clarify", END)
builder.add_edge("search", END)
graph = builder.compile()


async def run_genie(user_id: UUID, message: str) -> GenieState:
    return await graph.ainvoke({"user_id": user_id, "message": message})

