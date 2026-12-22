from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import run_genie
from app.core.database import get_session
from app.core.security import bearer, get_current_user
from app.models import Conversation, Message, User
from app.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/api/genie", tags=["genie"])


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    user: User = Depends(get_current_user),
    credentials: HTTPAuthorizationCredentials = Depends(bearer),
    session: AsyncSession = Depends(get_session),
):
    if request.conversation_id:
        conversation = (
            await session.execute(
                select(Conversation).where(
                    Conversation.id == request.conversation_id,
                    Conversation.user_id == user.id,
                )
            )
        ).scalar_one_or_none()
        if conversation is None:
            raise HTTPException(404, "Conversation not found")
        await session.commit()
    else:
        conversation = Conversation(user_id=user.id, title=request.message[:80], state={})

    # The tools have their own transactions. Persist the turn after they complete.
    result = await run_genie(credentials.credentials, request.message, conversation.state)
    recommendations = result.get("recommendations", [])
    preview = result.get("preview")
    conversation.state = {
        "last_filters": result.get("filters", {}),
        "dishes": [
            {"id": dish["id"], "name": dish["name"]}
            for restaurant in recommendations for dish in restaurant["matching_dishes"]
        ] if result["intent"] == "search" else conversation.state.get("dishes", []),
    }
    session.add(conversation)
    await session.flush()
    session.add_all([
        Message(conversation_id=conversation.id, role="user", content=request.message),
        Message(conversation_id=conversation.id, role="assistant", content=result["response"], tool_trace=result["trace"]),
    ])
    await session.commit()
    return ChatResponse(
        conversation_id=conversation.id,
        message=result["response"],
        recommendations=recommendations,
        tool_trace=result["trace"],
        asks_confirmation=preview is not None,
        asks_clarification=result.get("asks_clarification", False),
        preview=preview,
        order_id=result.get("order_id"),
        show_orders=result.get("show_orders", False),
        constraints=result.get("constraints", {}),
        provider_used=result.get("provider_used", "deterministic"),
    )
