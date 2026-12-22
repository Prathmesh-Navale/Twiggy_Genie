import asyncio
import time
import uuid
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.auth import router as auth_router
from app.api.commerce import router as commerce_router
from app.api.genie import router as genie_router
from app.api.groups import router as groups_router
from app.core.config import settings
from app.guardrails import GuardrailError
from app.mcp import mcp_app
from app.simulator.service import simulator_loop


@asynccontextmanager
async def lifespan(app: FastAPI):
    stop = asyncio.Event()
    task = asyncio.create_task(simulator_loop(stop)) if settings.order_simulator_enabled else None
    async with mcp_app.router.lifespan_context(mcp_app):
        yield
    stop.set()
    if task:
        await task


app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[settings.frontend_url],
    allow_credentials=True,
    allow_methods=["GET", "POST", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "Idempotency-Key", "X-Correlation-ID"],
)
app.include_router(auth_router)
app.include_router(commerce_router)
app.include_router(genie_router)
app.include_router(groups_router)


@app.middleware("http")
async def correlation_middleware(request: Request, call_next):
    correlation_id = request.headers.get("X-Correlation-ID", str(uuid.uuid4()))[:100]
    started = time.perf_counter()
    response = await call_next(request)
    response.headers["X-Correlation-ID"] = correlation_id
    response.headers["X-Response-Time-Ms"] = f"{(time.perf_counter() - started) * 1000:.1f}"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    return response


@app.exception_handler(GuardrailError)
async def guardrail_handler(_: Request, exc: GuardrailError):
    return JSONResponse(status_code=409, content={"error": {"code": exc.code, "message": str(exc)}})


@app.get("/health")
async def health():
    return {"status": "ok"}


@app.get("/ready")
async def ready():
    return {"status": "ready"}


# Mounted last so normal REST and health routes remain reachable.
app.mount("/", mcp_app)
