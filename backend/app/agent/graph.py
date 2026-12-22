import re
from typing import Any, TypedDict

from fastapi import HTTPException
from langgraph.graph import END, START, StateGraph

from app.agent.provider import interpret_search
from app.agent.tools import GenieTools
from app.guardrails import GuardrailError, GuardrailService

NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "do": 2}
NUMBER = r"(\d+|" + "|".join(NUMBERS) + r")\b"
ALLERGENS = r"peanuts?|groundnuts?|tree[ _-]?nuts?|nuts|dairy|milk|lactose|gluten|wheat|soy|eggs?|shellfish|prawns?|shrimp|sesame|fish|mustard|celery|lupin|sulphites"
CUISINES = {
    "chinese": "Chinese", "biryani": "Biryani", "dessert": "Desserts",
    "south indian": "South Indian", "north indian": "North Indian",
}


class GenieState(TypedDict, total=False):
    token: str
    message: str
    memory: dict[str, Any]
    filters: dict[str, Any]
    constraints: dict[str, Any]
    intent: str
    quantity: int
    recommendations: list[dict[str, Any]]
    response: str
    trace: list[dict[str, Any]]
    asks_clarification: bool
    preview: dict[str, Any]
    order_id: str
    show_orders: bool
    provider_used: str


def quantity_from(value: str) -> int:
    return NUMBERS[value] if value in NUMBERS else int(value)


async def understand(state: GenieState) -> GenieState:
    text = state["message"].lower().strip().rstrip(".!?")
    filters = dict(state["memory"].get("last_filters", {}))
    changes: dict[str, Any] = {"intent": "search", "trace": []}
    if re.fullmatch(r"(?:yes(?: please)?|yep|yeah|okay|ok|sure|confirm(?: (?:it|(?:the|my) order))?|place (?:it|(?:the|my) order))", text):
        return {**changes, "intent": "consent"}
    if re.search(r"\b(?:track|where is|status of)\b.*\border\b|^(?:show )?my (?:latest )?orders?$", text):
        return {**changes, "intent": "track"}
    if re.fullmatch(r"(?:checkout|check out|review (?:my |the )?order|preview(?: (?:my |the )?order)?)", text):
        return {**changes, "intent": "preview"}
    budget = re.search(r"(?:under|within|andar|budget(?: of)?(?: is)?|up to|at most)\s*(?:₹|rs\.?\s*)?([\d,]+)", text)
    if not budget:
        budget = re.search(r"(?:₹|rs\.?\s*)([\d,]+)\s*(?:ke\s*)?(?:andar|under)", text)
    if budget:
        filters["budget"] = int(budget.group(1).replace(",", ""))
    if re.search(r"\bjain\b", text):
        filters["dietary_preference"] = "jain"
    elif re.search(r"\b(?:vegetarian|veg)\b", text) and not re.search(r"non[- ]?veg", text):
        # Keep a previously stated Jain preference, which is also vegetarian.
        filters.setdefault("dietary_preference", "veg")
    allergens = set(filters.get("allergens", []))
    for match in re.finditer(
        rf"\b(?:no|without|avoid|allergic to|allergy to)\s+((?:{ALLERGENS})(?:(?:\s+and\s+|,\s*)(?:{ALLERGENS}))*)"
        rf"|\b({ALLERGENS})\s*(?:-?free|nahi|allergy)\b", text
    ):
        allergens.update(GuardrailService.normalize_allergens(re.findall(ALLERGENS, match.group(1) or match.group(2))))
    if allergens:
        filters["allergens"] = sorted(allergens)
    quantity = re.match(r"(?:make (?:it |that )?|(?:set|change) (?:the )?quantity to )" + NUMBER, text)
    if quantity:
        return {**changes, "intent": "quantity", "quantity": quantity_from(quantity.group(1)), "filters": filters}
    if re.match(r"(?:remove|delete|take out)\b", text):
        return {**changes, "intent": "remove", "filters": filters}
    if re.search(r"\b(?:add|choose|select|i'll take)\b", text):
        return {**changes, "intent": "add", "filters": filters}
    if re.search(r"\b(?:less spicy|mild|not spicy|no spice)\b", text):
        filters.pop("spice_level", None)
        filters["max_spice_level"] = 2
        if re.search(r"\b(?:swap|replace)\b", text):
            return {**changes, "intent": "swap", "filters": filters}
    elif re.search(r"\b(?:spicy|teekha|masaledar)\b", text):
        filters.pop("max_spice_level", None)
        filters["spice_level"] = 3
    eta = re.search(r"\b(\d+)\s*(?:minutes?|mins?)\b", text)
    if eta and 1 <= int(eta.group(1)) <= 300:
        filters["max_eta_minutes"] = int(eta.group(1))
    if re.search(r"\b(?:high[- ]protein|low[- ]calorie)\b", text):
        return {**changes, "filters": filters, "intent": "nutrition"}
    if text in {"something nice", "food", "anything", "surprise me"} and not filters:
        return {**changes, "intent": "clarify"}
    for term, cuisine in CUISINES.items():
        if term in text:
            filters["cuisine"] = cuisine
            break
    specific = re.search(r"\b(?:chicken biryani|paneer biryani|prawn curry|egg fried rice|spice house \d+)\b", text)
    if specific:
        filters["text"] = specific.group().replace("biryanis", "biryani")
    elif "paneer biryanis" in text:
        filters["text"] = "paneer biryani"
    elif any(term in text for term in CUISINES):
        filters.pop("text", None)
    hint = await interpret_search(state["message"])
    if hint is not None:
        changes["provider_used"] = "llm"
        if hint.text and not specific and not re.search(r"\b(?:less|more|cheaper|under|within)\b", text):
            filters["text"] = hint.text
        if hint.cuisine and not any(term in text for term in CUISINES):
            filters["cuisine"] = hint.cuisine
    amount = re.search(r"^order\s+" + NUMBER, text) or re.search(r"\bfor\s+" + NUMBER, text)
    if amount:
        filters["quantity"] = quantity_from(amount.group(1))
    return {**changes, "filters": filters}


def clarify(message: str) -> GenieState:
    return {"response": message, "asks_clarification": True}


def cart_constraints(filters: dict[str, Any]) -> dict[str, Any]:
    return {key: filters[name] for key, name in {
        "hard_budget": "budget", "request_allergens": "allergens", "dietary_preference": "dietary_preference",
    }.items() if name in filters}


def select_item(items: list[dict], message: str, name_key: str) -> dict | None:
    lower = message.casefold()
    named = [item for item in items if item[name_key].casefold() in lower]
    if named:
        return max(named, key=lambda item: len(item[name_key]))
    return items[0] if len(items) == 1 else None


async def act(state: GenieState) -> GenieState:
    trace: list[dict[str, Any]] = []
    tools = GenieTools(state["token"], trace)
    filters = state.get("filters", state["memory"].get("last_filters", {}))
    constraints = cart_constraints(filters)
    try:
        if filters.get("budget", 0) > 100_000:
            return {**clarify("Choose an order budget up to ₹100,000."), "trace": trace, "filters": state["memory"].get("last_filters", {})}
        previous = cart_constraints(state["memory"].get("last_filters", {}))
        if constraints and constraints != previous:
            await tools.call(
                "update_order_preferences", hard_budget=constraints.get("hard_budget"),
                allergens=constraints.get("request_allergens"),
                dietary_preference=constraints.get("dietary_preference"), retain_constraints=True,
            )
        result = await execute(state, tools, filters, constraints)
    except GuardrailError as exc:
        result = {"response": str(exc)}
    except HTTPException as exc:
        if exc.status_code == 401:
            raise
        result = {"response": str(exc.detail)}
    return {**result, "trace": trace, "filters": filters}


async def execute(state: GenieState, tools: GenieTools, filters: dict, constraints: dict) -> GenieState:
    intent = state["intent"]
    if intent == "consent":
        return {"response": "Review the exact total and delivery address in your cart, then use the confirmation button to place your simulated order."}
    if intent == "nutrition":
        return clarify("The catalog does not list nutrition values. Is there a dish or cuisine you’d like to search for?")
    if intent == "clarify":
        return clarify("What would you like to eat? A dish, cuisine, or budget is enough to start.")
    if intent == "track":
        orders = (await tools.call("get_order_history", limit=1))["orders"]
        if not orders:
            return {"response": "You haven’t placed any orders yet.", "show_orders": True}
        order = (await tools.call("track_order", order_id=orders[0]["id"]))["order"]
        return {"response": f"Your latest order is {order['status'].replace('_', ' ').lower()}.", "order_id": order["id"], "show_orders": True}
    if intent == "preview":
        preview = await tools.call("preview_order")
        return {
            "response": f"Your exact total is ₹{preview['cart']['total']:,.2f}. Review the address and confirm in the cart.",
            "preview": preview,
        }
    if intent == "search":
        quantity = filters.get("quantity", 1)
        if not 1 <= quantity <= 50:
            return clarify("How many would you like? Choose a quantity from 1 to 50.")
        query = {key: value for key, value in filters.items() if key != "quantity"}
        results = (await tools.call("search_restaurants", **query, order_quantity=quantity, limit=5))["results"]
        if not results:
            return {"response": "I couldn’t find a match within your constraints. Is there another dish or cuisine you’d like to try?"}
        best = results[0]["matching_dishes"][0]
        return {
            "response": f"My top match is {best['name']} from {results[0]['name']} at ₹{best['price']:,.2f} each. Choose a dish to add{f' {quantity} servings' if quantity > 1 else ' it'}.",
            "recommendations": results, "constraints": {**constraints, "quantity": quantity},
        }
    if intent == "add":
        dishes = state["memory"].get("dishes", [])
        dish = select_item(dishes, state["message"], "name")
        if dish is None:
            return clarify("Which recommended dish should I add? You can give its name or use Add to Cart.")
        cart = (await tools.call("add_to_cart", dish_id=dish["id"], quantity=filters.get("quantity", 1), **constraints))["cart"]
        return {"response": f"Added {dish['name']}. Your cart total is ₹{cart['total']:,.2f}."}

    cart = (await tools.call("view_cart"))["cart"]
    item = select_item(cart["items"], state["message"], "dish_name")
    if item is None:
        options = ", ".join(item["dish_name"] for item in cart["items"])
        return clarify(f"Which dish in your cart do you mean? {options}" if options else "Your cart is empty. Which dish would you like to add?")
    if intent == "remove":
        await tools.call("remove_from_cart", dish_id=item["dish_id"])
        return {"response": f"Removed {item['dish_name']} from your cart."}
    if intent == "quantity":
        quantity = state["quantity"]
        if not 1 <= quantity <= 50:
            return clarify("Choose a quantity from 1 to 50.")
        await tools.call("update_cart_item", dish_id=item["dish_id"], quantity=quantity)
        return {"response": f"Set {item['dish_name']} to {quantity} in your cart."}

    max_spice = min(item["spice_level"] - 1, filters.get("max_spice_level", 2))
    if max_spice < 0:
        return {"response": f"{item['dish_name']} is already at the lowest spice level."}
    menu = await tools.call(
        "get_menu", restaurant_id=item["restaurant_id"], allergens=filters.get("allergens"),
        dietary_preference=filters.get("dietary_preference"), max_spice_level=max_spice,
        max_eta_minutes=filters.get("max_eta_minutes"),
    )
    for dish in menu["dishes"]:
        try:
            await tools.call("swap_cart_item", dish_id=item["dish_id"], replacement_id=dish["id"], **constraints)
        except GuardrailError as exc:
            if exc.code not in {"BUDGET_EXCEEDED", "ALLERGEN_CONFLICT", "DIETARY_CONFLICT", "CART_INVALID"}:
                raise
            continue
        return {"response": f"Swapped {item['dish_name']} for {dish['name']} at the same quantity."}
    return {"response": "I couldn’t find a less spicy replacement at the same restaurant within your constraints."}


builder = StateGraph(GenieState)
builder.add_node("understand", understand)
builder.add_node("act", act)
builder.add_edge(START, "understand")
builder.add_edge("understand", "act")
builder.add_edge("act", END)
graph = builder.compile()


async def run_genie(token: str, message: str, memory: dict[str, Any]) -> GenieState:
    return await graph.ainvoke({"token": token, "message": message, "memory": memory})
