import time
from typing import Any

from fastapi import HTTPException
from mcp.server.auth.middleware.auth_context import auth_context_var
from mcp.server.auth.middleware.bearer_auth import AuthenticatedUser

from app.guardrails import GuardrailError
from app.mcp.server import TwiggyTokenVerifier, mcp_server


class GenieTools:
    """Call the same registered, authenticated handlers as external MCP clients."""

    def __init__(self, token: str, trace: list[dict[str, Any]]):
        self.token = token
        self.trace = trace

    async def call(self, name: str, **arguments: Any) -> dict[str, Any]:
        started = time.perf_counter()
        status = "completed"
        summary = "Authenticated commerce result"
        access = await TwiggyTokenVerifier().verify_token(self.token)
        if access is None:
            raise HTTPException(401, "Invalid commerce session")
        context = auth_context_var.set(AuthenticatedUser(access))
        try:
            result = await mcp_server.call_tool(name, arguments)
            if getattr(result, "is_error", False) or result.structured_content is None:
                raise GuardrailError("TOOL_ERROR", "Commerce could not complete this request")
            return result.structured_content
        except Exception as exc:
            status = "rejected"
            reason = exc.__cause__ or exc
            if isinstance(reason, GuardrailError):
                summary = reason.code
                raise reason from None
            if isinstance(reason, HTTPException):
                summary = f"HTTP {reason.status_code}"
                raise reason from None
            summary = "Tool unavailable"
            raise
        finally:
            auth_context_var.reset(context)
            self.trace.append({
                "name": name, "duration_ms": round((time.perf_counter() - started) * 1000, 2),
                "status": status, "summary": summary,
            })
