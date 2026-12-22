import json
import logging
from collections.abc import AsyncIterator
from contextlib import aclosing
from datetime import UTC, datetime
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import StreamingResponse
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent.graph import graph
from app.core.database import SessionLocal
from app.core.security import bearer, get_current_user
from app.mcp.server import turn_connection
from app.models import Conversation, GenieTurn, Message, OrderConfirmation, User, UserProfile
from app.schemas import ChatRequest, ChatResponse
from app.services import commerce

router = APIRouter(prefix="/api/genie", tags=["genie"])
logger = logging.getLogger(__name__)


async def get_conversation(session: AsyncSession, user_id: UUID, conversation_id: UUID) -> Conversation:
    conversation = await session.scalar(
        select(Conversation).where(Conversation.id == conversation_id, Conversation.user_id == user_id)
    )
    if conversation is None:
        raise HTTPException(404, "Conversation not found")
    return conversation


async def replay_turn(session: AsyncSession, user_id: UUID, receipt: GenieTurn, request: ChatRequest) -> ChatResponse:
    if receipt.message != request.message or receipt.input_conversation_id != request.conversation_id:
        raise HTTPException(409, "Request ID already belongs to a different chat turn")
    answer = ChatResponse.model_validate(receipt.response)
    cart = await commerce.find_active_cart(session, user_id)
    answer.cart = await commerce.serialize_cart(session, cart, user_id, validate=True) if cart else None
    if answer.preview:
        confirmation = await session.get(OrderConfirmation, answer.preview.confirmation_id)
        _, address, _ = await commerce.load_user_context(session, user_id)
        if (
            confirmation is None or confirmation.used_at is not None
            or answer.preview.expires_at <= datetime.now(UTC)
            or cart is None or answer.cart.validation_status != "valid"
            or answer.cart != answer.preview.cart
            or address is None or commerce.address_snapshot(address) != confirmation.address_snapshot
        ):
            answer.preview = None
            answer.asks_confirmation = False
            answer.message = "I already handled this request. Review the current cart for a fresh checkout preview."
    return answer


async def chat_events(request: ChatRequest, user_id: UUID, token: str) -> AsyncIterator[dict]:
    async with SessionLocal.begin() as session:
        # The user lock covers the conversation, cart, preview, and idempotency
        # receipt. A disconnect before commit rolls back all four together.
        await commerce.lock_user(session, user_id)
        receipt = await session.get(GenieTurn, (user_id, request.request_id)) if request.request_id else None
        if receipt:
            answer = await replay_turn(session, user_id, receipt, request)
        else:
            conversation = (
                await get_conversation(session, user_id, request.conversation_id)
                if request.conversation_id
                else Conversation(user_id=user_id, title=request.message[:80], state={})
            )
            context = turn_connection.set(await session.connection())
            try:
                async with aclosing(graph.astream(
                    {"token": token, "message": request.message, "memory": conversation.state},
                    stream_mode=["custom", "values"],
                )) as events:
                    async for mode, result in events:
                        if mode == "custom":
                            yield result
                        else:
                            state = result
            finally:
                turn_connection.reset(context)
            if state["intent"] == "remember_spicy":
                profile = await session.get(UserProfile, user_id)
                profile.prefer_spicy = state["prefer_spicy"]
                profile.preference_version += 1
            recommendations = state.get("recommendations", [])
            preview = state.get("preview")
            conversation.state = {
                "last_filters": state.get("filters", conversation.state.get("last_filters", {})),
                "dishes": [
                    {"id": dish["id"], "name": dish["name"]}
                    for restaurant in recommendations for dish in restaurant["matching_dishes"]
                ] if state["intent"] == "search" else conversation.state.get("dishes", []),
            }
            session.add(conversation)
            await session.flush()
            session.add_all([
                Message(conversation_id=conversation.id, role="user", content=request.message),
                Message(conversation_id=conversation.id, role="assistant", content=state["response"], tool_trace=state["trace"]),
            ])
            cart = await commerce.find_active_cart(session, user_id)
            answer = ChatResponse(
                conversation_id=conversation.id,
                message=state["response"],
                recommendations=recommendations,
                tool_trace=state["trace"],
                asks_confirmation=preview is not None,
                asks_clarification=state.get("asks_clarification", False),
                preview=preview,
                cart=await commerce.serialize_cart(session, cart, user_id, validate=True) if cart else None,
                order_id=state.get("order_id"),
                order_status=state.get("order_status"),
                show_orders=state.get("show_orders", False),
                constraints=state.get("constraints", {}),
                provider_used=state.get("provider_used", "deterministic"),
            )
            if request.request_id:
                session.add(GenieTurn(
                    user_id=user_id, request_id=request.request_id,
                    input_conversation_id=request.conversation_id, message=request.message,
                    response=answer.model_dump(mode="json"),
                ))
    yield {"type": "text", "text": answer.message}
    yield {"type": "final", "result": answer.model_dump(mode="json")}


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    async with aclosing(chat_events(request, user.id, credentials.credentials)) as events:
        async for event in events:
            if event["type"] == "final":
                return event["result"]


@router.post("/chat/stream")
async def chat_stream(
    request: ChatRequest,
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
):
    if request.conversation_id:
        async with SessionLocal() as session:
            await get_conversation(session, user.id, request.conversation_id)

    async def stream():
        try:
            async with aclosing(chat_events(request, user.id, credentials.credentials)) as events:
                async for event in events:
                    yield f"event: {event['type']}\ndata: {json.dumps(event, ensure_ascii=False)}\n\n"
        except HTTPException as exc:
            event = {"message": exc.detail}
            yield f"event: error\ndata: {json.dumps(event)}\n\n"
        except Exception:
            logger.exception("Genie chat stream failed")
            yield 'event: error\ndata: {"message":"Genie could not complete this turn. Retry to recover the result."}\n\n'

    return StreamingResponse(stream(), media_type="text/event-stream", headers={
        "Cache-Control": "no-cache, no-transform", "X-Accel-Buffering": "no",
    })
