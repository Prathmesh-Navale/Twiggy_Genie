from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

import jwt
from fastapi import Depends, HTTPException, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from jwt import InvalidTokenError
from pwdlib import PasswordHash

from app.core.config import settings

password_hash = PasswordHash.recommended()
bearer = HTTPBearer(auto_error=False)


def hash_password(password: str) -> str:
    return password_hash.hash(password)


def verify_password(password: str, hashed: str) -> bool:
    return password_hash.verify(password, hashed)


def create_access_token(user_id: UUID, *, evaluation: bool = False) -> str:
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": str(user_id),
        "iat": now,
        "exp": now + timedelta(minutes=settings.access_token_minutes),
        "aud": "twiggy-mcp",
        "evaluation": evaluation,
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=settings.jwt_algorithm)


def decode_access_token(token: str) -> dict[str, Any]:
    try:
        return jwt.decode(
            token,
            settings.jwt_secret,
            algorithms=[settings.jwt_algorithm],
            audience="twiggy-mcp",
        )
    except InvalidTokenError as exc:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid token") from exc


async def get_current_user(credentials: HTTPAuthorizationCredentials | None = Depends(bearer)):
    from app.models import User

    if credentials is None:
        raise HTTPException(status_code=401, detail="Bearer token required")
    payload = decode_access_token(credentials.credentials)
    async with SessionLocal() as session:  # isolated dependency also usable by MCP middleware
        user = await session.get(User, UUID(payload["sub"]))
        if user is None or not user.is_active:
            raise HTTPException(status_code=401, detail="User unavailable")
        return user


# Import placed last to avoid a settings/database import cycle.
from app.core.database import SessionLocal  # noqa: E402

