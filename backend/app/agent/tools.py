import time
from typing import Any

from fastapi import HTTPException
from langgraph.config import get_stream_writer
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser

from app.guardrails import GuardrailError
from app.mcp.server import TwiggyTokenVerifier, mcp_server

ACTIVITY = {
    "search_restaurants": ("Searching the catalog", "Catalog search finished"),
    "get_menu": ("Checking the restaurant menu", "Menu checked"),
    "view_cart": ("Checking your cart", "Cart checked"),
    "prepare_order": ("Checking the exact total and preparing checkout", "Cart and checkout preview prepared"),
    "preview_order": ("Reviewing the current cart and address", "Checkout preview prepared"),
    "add_to_cart": ("Adding the selected dish", "Dish added to your cart"),
    "update_cart_item": ("Updating the quantity", "Cart quantity updated"),
    "remove_from_cart": ("Removing the selected dish", "Dish removed from your cart"),
    "swap_cart_item": ("Checking the replacement", "Cart dish replaced"),
    "update_order_preferences": ("Checking your order constraints", "Order constraints applied"),
    "get_order_history": ("Looking up your orders", "Order history checked"),
    "track_order": ("Checking order status", "Order status updated"),
}


class GenieTools:
    """Call the same registered, authenticated handlers as external MCP clients."""

    def __init__(self, token: str, trace: list[dict[str, Any]]):
        self.token = token
        self.trace = trace

    async def call(self, name: str, **arguments: Any) -> dict[str, Any]:
        started = time.perf_counter()
        opening, summary = ACTIVITY[name]
        writer = get_stream_writer()
        writer({"type": "tool", "name": name, "status": "started", "summary": opening})
        context = None
        status = "rejected"
        rejection = "This step could not be completed."
        try:
            access = await TwiggyTokenVerifier().verify_token(self.token)
            if access is None:
                raise HTTPException(401, "Invalid commerce session")
            context = auth_context_var.set(AuthenticatedUser(access))
            result = await mcp_server.call_tool(name, arguments)
            if getattr(result, "is_error", False) or result.structured_content is None:
                raise GuardrailError("TOOL_ERROR", "Commerce could not complete this request")
            data = result.structured_content
            status = "completed"
            if name == "search_restaurants":
                count = data["count"]
                summary = f"Found {count} matching restaurants." if count else "No restaurants matched the search."
            return data
        except Exception as exc:
            reason = exc.__cause__ or exc
            if isinstance(reason, GuardrailError):
                rejection = {
                    "BUDGET_EXCEEDED": "The total exceeds the requested budget.",
                    "ALLERGEN_CONFLICT": "A dish contains a blocked allergen.",
                    "DIETARY_CONFLICT": "A dish conflicts with the dietary restriction.",
                    "ADDRESS_REQUIRED": "A delivery address is required.",
                    "MULTI_RESTAURANT_CART": "The cart already contains food from another restaurant.",
                    "CART_INVALID": "The cart does not meet the current checkout constraints.",
                }.get(reason.code, rejection)
                raise reason from None
            if isinstance(reason, HTTPException):
                raise reason from None
            raise
        finally:
            if context is not None:
                auth_context_var.reset(context)
            entry = {
                "name": name, "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "status": status, "summary": summary if status == "completed" else rejection,
            }
            self.trace.append(entry)
            writer({"type": "tool", **entry})
