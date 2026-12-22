import re
from typing import Any, TypedDict

from fastapi import HTTPException
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph

from app.agent.hinglish import normalize_message
from app.agent.provider import interpret_search
from app.agent.tools import GenieTools
from app.guardrails import GuardrailError, GuardrailService

NUMBERS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6,
           "ek": 1, "do": 2, "teen": 3, "chaar": 4, "paanch": 5, "chhe": 6}
NUMBER = r"(\d+|" + "|".join(NUMBERS) + r")\b"
ORDER = r"^(?:(?:please|can you|could you|i want to|i'd like to)\s+)?order(?:\s+me)?(?:\s+|$)"
BUDGET = re.compile(
    r"(?:under|within|andar|budget(?: of)?(?: is)?|up to|at most)\s*(?:₹|rs\.?\s*|inr\s*)?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)(?!\d|[,.]\d|\s*(?:minutes?|mins?|hours?|hrs?|ghant[ae])\b)",
)
ETA = re.compile(r"\b(\d+)\s*(minutes?|mins?|hours?|hrs?|ghant[ae])\b")
POST_BUDGET = re.compile(
    r"(?<!\w)(?:₹\s*|rs\.?\s*|inr\s*)?((?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d+)?)\s*"
    r"(?:(?:rupees?|rupaye?)?\s+ke\s+(?:andar|neeche|under)|(?:rupees?|rupaye?)\s+(?:tak|max))\b"
)
ALLERGENS = (
    r"peanuts?|groundnuts?|moongph?ali|mungph?ali|tree[ _-]?nuts?|nuts|cashews?|almonds?|badam|kaju|"
    r"dairy|milk|doodh|lactose|gluten|wheat|geh[uū]n?|soy|eggs?|and[ae]|"
    r"shellfish|prawns?|shrimp|sesame|til|fish|mustard|celery|lupin|sulphites"
)
ALLERGEN_LIST = rf"(?:{ALLERGENS})(?:(?:\s+(?:and|aur|ya)\s+|,\s*)(?:{ALLERGENS}))*"
EXCLUSION = re.compile(rf"\b(?:no|without|avoid|allergic to|allergy to|bina)\s+({ALLERGEN_LIST})\b|\b({ALLERGEN_LIST})\s*(?:-?free|nahin?|mat(?:\s+(?:dalna|daalna))?|(?:se\s+)?allergy)\b")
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
    dish_id: str
    recommendations: list[dict[str, Any]]
    response: str
    trace: list[dict[str, Any]]
    asks_clarification: bool
    preview: dict[str, Any]
    order_id: str
    order_status: str
    show_orders: bool
    provider_used: str
    prefer_spicy: bool


def quantity_from(value: str) -> int:
    return NUMBERS[value] if value in NUMBERS else int(value)


async def understand(state: GenieState) -> GenieState:
    text = normalize_message(state["message"])
    filters = dict(state["memory"].get("last_filters", {}))
    changes: dict[str, Any] = {"intent": "search", "trace": []}
    explicit_order = re.match(ORDER, text)
    hindi_order = re.search(r"\border\s+(?:kar\s+do|karo|kar\s+dena)\b", text)
    browsing = re.search(r"\b(?:dikhao|batao|suggest|options?)\b", text)
    if (explicit_order or hindi_order) and not browsing:
        changes["intent"] = "prepare"
    if re.fullmatch(r"(?:remember|save)(?: that)? i (?:like|prefer) (spicy|mild)(?: food| dishes)?", text):
        return {**changes, "intent": "remember_spicy", "prefer_spicy": "spicy" in text}
    if re.match(r"^(?:remember|save my)\b", text):
        return {**changes, "intent": "memory_help"}
    if re.search(r"\b(?:haan|han|ji)\b.*\bconfirm\b|^confirm\s+kar\s+do$|^(?:haan|han|ji haan)$", text):
        return {**changes, "intent": "consent"}
    if re.fullmatch(r"(?:yes(?: please)?|yep|yeah|okay|ok|sure|confirm(?: (?:it|(?:the|my) order))?|place (?:it|(?:the|my) order))", text):
        return {**changes, "intent": "consent"}
    if re.search(r"\b(?:track|where is|status of)\b.*\border\b|^(?:show )?my (?:latest )?orders?$", text):
        return {**changes, "intent": "track"}
    if re.fullmatch(r"(?:checkout|check out|review (?:my |the )?order|preview(?: (?:my |the )?order)?)", text):
        return {**changes, "intent": "preview"}
    budget = POST_BUDGET.search(text) or BUDGET.search(text)
    if not budget:
        budget = re.search(r"(?:₹|rs\.?\s*)([\d,]+)\s*(?:ke\s*)?(?:andar|under)", text)
    if budget:
        amount, _, _ = budget.group(1).replace(",", "").partition(".")
        # Catalog tools accept whole rupees. Rounding a cap down preserves it.
        filters["budget"] = int(amount)
    if re.search(r"\b(?:jain|veg|non[- ]?veg)\s+nahin?\b", text):
        return {**changes, "intent": "clarify_diet"}
    if re.search(r"\bjain\b", text):
        filters["dietary_preference"] = "jain"
    elif re.search(r"\b(?:vegetarian|veg|shakahari)\b", text) and not re.search(r"non[- ]?veg", text):
        # Keep a previously stated Jain preference, which is also vegetarian.
        filters.setdefault("dietary_preference", "veg")
    allergens = set(filters.get("allergens", []))
    exclusions = list(EXCLUSION.finditer(text))
    for match in exclusions:
        allergens.update(GuardrailService.normalize_allergens(re.findall(ALLERGENS, match.group(1) or match.group(2))))
        if re.match(r"\s+(?:and|aur|ya)\s+[a-z]", text[match.end():]):
            return {**changes, "intent": "clarify_allergen"}
    unmatched = EXCLUSION.sub("", text)
    unmatched = re.sub(r"\b(?:no|without) spice\b", "", unmatched)
    if re.search(r"\b(?:allerg\w*|bina|without|avoid|nahin?)\b|\bno\s+\w+", unmatched):
        return {**changes, "intent": "clarify_allergen"}
    if allergens:
        filters["allergens"] = sorted(allergens)
    eta = ETA.search(text)
    if eta:
        minutes = int(eta.group(1)) * (60 if eta.group(2).startswith(("h", "gh")) else 1)
        if not 1 <= minutes <= 300:
            return {**changes, "intent": "invalid_eta"}
        filters["max_eta_minutes"] = minutes
    if EXCLUSION.fullmatch(text) or re.fullmatch(
        rf"(?:no|without|avoid|i am allergic to)\s+(?:{ALLERGENS})(?:(?:\s+and\s+|,\s*)(?:{ALLERGENS}))*",
        text,
    ) or (budget and re.fullmatch(r"\s*(?:today|aaj)?\s*", text.replace(budget.group(), "", 1))) or re.fullmatch(
        r"(?:(?:within|in|under|up to|at most)\s+)?\d+\s*(?:minutes?|mins?|hours?|hrs?|ghant[ae])"
        r"(?:\s+(?:mein|me)(?:\s+chahiye)?)?", text,
    ):
        changes["intent"] = "preferences"
    quantity = re.match(r"(?:make (?:it |that )?|(?:set|change) (?:the )?quantity to )" + NUMBER, text)
    quantity = quantity or re.search(r"\b" + NUMBER + r"\s+kar\s+(?:do|dena)$", text)
    if quantity:
        if re.search(r"\d+(?:[.,]|\s*[-–]\s*)\d+|\b(?:or|ya)\b", text):
            return {**changes, "intent": "clarify_quantity"}
        return {**changes, "intent": "quantity", "quantity": quantity_from(quantity.group(1)), "filters": filters}
    if re.match(r"(?:remove|delete|take out)\b", text) or re.search(r"\b(?:hata|nikaal)\s+do$", text):
        return {**changes, "intent": "remove", "filters": filters}
    if re.match(r"(?:please )?(?:add|choose|select|i'll take)\b", text) or re.search(r"\badd\s+(?:karo|kar\s+do)$", text):
        return {**changes, "intent": "add", "filters": filters}
    if re.search(r"\b(?:less spicy|mild|not spicy|no spice)\b", text):
        filters.pop("spice_level", None)
        filters["max_spice_level"] = 2
        if re.search(r"\b(?:swap|replace)\b", text):
            return {**changes, "intent": "swap", "filters": filters}
    elif re.search(r"\b(?:spicy|teekha|masaledar)\b", text):
        filters.pop("max_spice_level", None)
        filters["spice_level"] = 3
    if re.search(r"\b(?:high[- ]protein|low[- ]calorie)\b", text):
        return {**changes, "filters": filters, "intent": "nutrition"}
    if text in {"something nice", "food", "anything", "surprise me"} and not filters:
        return {**changes, "intent": "clarify"}
    for term, cuisine in CUISINES.items():
        if term in text:
            filters["cuisine"] = cuisine
            break
    specific = re.search(r"\b(?:chicken biryani|paneer biryani(?:s)?|prawn curry|egg fried rice|spice house \d+)\b", text)
    if specific:
        filters["text"] = specific.group().replace("biryanis", "biryani")
    elif any(term in text for term in CUISINES):
        filters.pop("text", None)
    if hindi_order and changes["intent"] == "prepare":
        if re.search(r"\b(?:ya|or|mat|nahin?\s+order)\b", unmatched) or re.search(r"\d+\s*[-–]\s*\d+", text):
            return {**changes, "intent": "choose_dish", "filters": filters}
        subject = text[:hindi_order.start()] or text[hindi_order.end():]
        subject = BUDGET.sub("", POST_BUDGET.sub("", EXCLUSION.sub("", subject)))
        subject = ETA.sub("", subject)
        subject = re.sub(r"\b(?:mein|chahiye|aaj)\b", " ", subject)
        subject = re.sub(r"[^\w\s-]", " ", subject).strip()
        subject = re.sub(r"^(?:(?:mujhe|mere liye|please)\s+)+", "", subject)
        amount = re.match(NUMBER, subject)
        filters["quantity"] = quantity_from(amount[1]) if amount else 1
        if amount:
            subject = subject[amount.end():]
        if not specific:
            requested = re.sub(r"\b(?:mujhe|mere|liye|kuch|spicy|teekha|masaledar|veg|vegetarian|shakahari|jain|khana|please|plate|plates)\b", " ", subject)
            requested = " ".join(requested.split())
            filters.pop("text", None)
            if requested and not any(term in requested for term in CUISINES):
                filters["text"] = requested
        if not (cart_constraints(filters) or any(filters.get(key) for key in ("text", "cuisine", "spice_level", "max_spice_level"))):
            return {**changes, "intent": "clarify", "filters": filters}
        return {**changes, "filters": filters}
    if explicit_order and changes["intent"] == "prepare":
        subject = text[explicit_order.end():]
        if re.search(r"\bor\b", subject):
            return {**changes, "intent": "choose_dish", "filters": filters}
        if not subject:
            return {**changes, "intent": "clarify", "filters": filters}
        amount = re.match(NUMBER, subject)
        servings = re.search(r"\bfor\s+" + NUMBER, subject)
        filters["quantity"] = quantity_from((amount or servings).group(1)) if amount or servings else 1
        if amount:
            subject = subject[amount.end():].strip()
        if subject in {"it", "that", "that one", "the first one"}:
            dishes = state["memory"].get("dishes", [])
            if not dishes or (len(dishes) > 1 and subject != "the first one"):
                return {**changes, "intent": "choose_dish", "filters": filters}
            return {**changes, "filters": filters, "dish_id": dishes[0]["id"]}
        if not specific:
            requested = re.split(
                r"\b(?:under|within|up to|at most|no|without|avoid|for|arriv\w*)\b|[,.!?₹]",
                subject, maxsplit=1,
            )[0].strip()
            requested = re.sub(r"\b(?:something|anything|some|a|an|spicy|mild|vegetarian|veg|jain|food|dish|dishes|meal|lunch|dinner|please)\b", " ", requested)
            requested = " ".join(requested.split()).removeprefix("from ")
            filters.pop("text", None)
            if not any(term in requested for term in CUISINES) and requested:
                filters["text"] = requested
        if not (cart_constraints(filters) or any(filters.get(key) for key in ("text", "cuisine", "spice_level", "max_spice_level"))):
            return {**changes, "intent": "clarify", "filters": filters}
        return {**changes, "filters": filters}
    hint = await interpret_search(state["message"]) if changes["intent"] == "search" else None
    if hint is not None:
        changes["provider_used"] = "llm"
        if hint.text and not specific and not re.search(r"\b(?:less|more|cheaper|under|within)\b", text):
            filters["text"] = hint.text
        if hint.cuisine and not any(term in text for term in CUISINES):
            filters["cuisine"] = hint.cuisine
    amount = re.search(r"\bfor\s+" + NUMBER, text)
    if amount:
        filters["quantity"] = quantity_from(amount.group(1))
    return {**changes, "filters": filters}


def clarify(message: str) -> GenieState:
    return {"response": message, "asks_clarification": True}


def cart_constraints(filters: dict[str, Any]) -> dict[str, Any]:
    return {key: filters[name] for key, name in {
        "hard_budget": "budget", "request_allergens": "allergens", "dietary_preference": "dietary_preference",
        "max_eta_minutes": "max_eta_minutes",
    }.items() if name in filters}


def select_item(items: list[dict], message: str, name_key: str, *, prefer_ranked: bool = False) -> dict | None:
    lower = message.casefold()
    named = [item for item in items if item[name_key].casefold() in lower]
    if named:
        longest = max(named, key=lambda item: len(item[name_key]))
        name = longest[name_key].casefold()
        for item in named:
            other = item[name_key].casefold()
            if item is not longest and (other not in name or (other == name and not prefer_ranked)):
                return None
        return longest
    return items[0] if len(items) == 1 else None


async def act(state: GenieState) -> GenieState:
    trace: list[dict[str, Any]] = []
    tools = GenieTools(state["token"], trace)
    filters = state.get("filters", state["memory"].get("last_filters", {}))
    constraints = cart_constraints(filters)
    try:
        if filters.get("budget", 0) > 100_000:
            return {**clarify("Choose an order budget up to ₹100,000."), "trace": trace, "filters": state["memory"].get("last_filters", {})}
        if constraints and state["intent"] in {"preferences", "preview"}:
            await tools.call(
                "update_order_preferences", hard_budget=constraints.get("hard_budget"),
                allergens=constraints.get("request_allergens"),
                dietary_preference=constraints.get("dietary_preference"), retain_constraints=True,
                max_eta_minutes=constraints.get("max_eta_minutes"),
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
    if intent == "remember_spicy":
        taste = "spicy" if state["prefer_spicy"] else "mild"
        return {"response": f"I saved your preference for {taste} food. You can edit or clear it in Preferences."}
    if intent == "memory_help":
        return clarify("Use Preferences to save a diet, allergens, or an advisory budget. You can also tell me to remember that you like spicy or mild food.")
    if intent == "clarify_allergen":
        return clarify("Which ingredient or allergen should I exclude?")
    if intent == "clarify_diet":
        return clarify("Which diet should I use for this order? Your saved restrictions also apply.")
    if intent == "clarify_quantity":
        return clarify("What exact quantity would you like? Choose a whole number from 1 to 50.")
    if intent == "consent":
        return {"response": "Review the exact total and delivery address in your cart, then use the confirmation button to place your simulated order."}
    if intent == "nutrition":
        return clarify("The catalog does not list nutrition values. Is there a dish or cuisine you’d like to search for?")
    if intent == "clarify":
        return clarify("What would you like to eat? A dish, cuisine, or budget is enough to start.")
    if intent == "choose_dish":
        return clarify("Which recommended dish should I prepare? Tell me its name.")
    if intent == "invalid_eta":
        return clarify("What is the maximum delivery time? Choose a limit from 1 to 300 minutes.")
    if intent == "preferences":
        return {"response": "I’ve applied those restrictions to this order."}
    if intent == "track":
        orders = (await tools.call("get_order_history", limit=1))["orders"]
        if not orders:
            return {"response": "You haven’t placed any orders yet.", "show_orders": True}
        order = (await tools.call("track_order", order_id=orders[0]["id"]))["order"]
        return {"response": f"Your latest order is {order['status'].replace('_', ' ').lower()}.", "order_id": order["id"], "order_status": order["status"], "show_orders": True}
    if intent == "preview":
        preview = await tools.call("preview_order")
        return {
            "response": f"Your exact total is ₹{preview['cart']['total']:,.2f}. Review the address and confirm in the cart.",
            "preview": preview,
        }
    if intent in {"search", "prepare"}:
        quantity = filters.get("quantity", 1)
        if not 1 <= quantity <= 50:
            return clarify("How many would you like? Choose a quantity from 1 to 50.")
        preparing = intent == "prepare"
        cart = None
        if preparing:
            get_stream_writer()({"type": "text", "text": "I’ll check your cart and look for a dish that meets your request."})
            cart = (await tools.call("view_cart", create=False))["cart"]
        query = {key: value for key, value in filters.items() if key != "quantity"}
        results = (await tools.call("search_restaurants", **query, order_quantity=quantity, limit=50 if preparing else 5, for_cart=preparing, dish_id=state.get("dish_id")))["results"]
        if not results:
            if preparing and cart and cart["items"]:
                return clarify("I couldn’t find a match that fits your constraints alongside the existing cart. Would you like to adjust the cart before trying again?")
            if preparing:
                limits = ["diet and allergen restrictions"]
                if "budget" in filters:
                    limits.append(f"₹{filters['budget']:,} total including fees and tax")
                if "max_eta_minutes" in filters:
                    limits.append(f"a {filters['max_eta_minutes']}-minute delivery estimate")
                return {"response": f"I couldn’t find an available match that meets {', '.join(limits)}."}
            return {"response": "I couldn’t find a match within your constraints. Is there another dish or cuisine you’d like to try?"}
        best = results[0]["matching_dishes"][0]
        if preparing:
            try:
                preview = await tools.call("prepare_order", dish_id=best["id"], quantity=quantity, **constraints)
            except GuardrailError as exc:
                if cart and cart["items"]:
                    return clarify(f"The existing cart can’t be checked out with this request. {exc}. Would you like to adjust it?")
                raise
            eta = preview["cart"]["estimated_delivery_minutes"]
            return {
                "response": f"Prepared {quantity} × {best['name']} from {results[0]['name']}. Your total is ₹{preview['cart']['total']:,.2f}, with an estimated delivery time of {eta} minutes. Review the preview to confirm.",
                "preview": preview, "constraints": {**constraints, "quantity": quantity},
            }
        return {
            "response": f"My top match is {best['name']} from {results[0]['name']} at ₹{best['price']:,.2f} each. Choose a dish to add{f' {quantity} servings' if quantity > 1 else ' it'}.",
            "recommendations": results, "constraints": {**constraints, "quantity": quantity},
        }
    if intent == "add":
        dishes = state["memory"].get("dishes", [])
        dish = select_item(dishes, state["message"], "name", prefer_ranked=True)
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
        await tools.call("update_cart_item", dish_id=item["dish_id"], quantity=quantity, **constraints)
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
