from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.agent import run_genie
from app.core.database import get_session
from app.core.security import get_current_user
from app.models import Conversation, Message, User
from app.schemas import ChatRequest, ChatResponse

router = APIRouter(prefix="/api/genie", tags=["genie"])


@router.post("/chat", response_model=ChatResponse)
async def chat(
    request: ChatRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_session),
):
    conversation = None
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
    else:
        conversation = Conversation(
            user_id=user.id,
            title=request.message[:80],
            state={},
        )
        session.add(conversation)
        await session.flush()
    session.add(Message(conversation_id=conversation.id, role="user", content=request.message))
    result = await run_genie(user.id, request.message)
    conversation.state = {"last_filters": result.get("filters", {})}
    session.add(Message(
        conversation_id=conversation.id,
        role="assistant",
        content=result["response"],
        tool_trace=result.get("trace", []),
    ))
    await session.commit()
    return ChatResponse(
        conversation_id=conversation.id,
        message=result["response"],
        recommendations=result.get("recommendations", []),
        tool_trace=result.get("trace", []),
    )
