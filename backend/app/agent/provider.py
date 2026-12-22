import logging
from typing import Literal

import httpx
from pydantic import BaseModel, Field

from app.core.config import settings

logger = logging.getLogger(__name__)


class SearchHint(BaseModel):
    text: str | None = Field(None, max_length=120)
    cuisine: Literal[
        "Biryani", "Chinese", "Desserts", "North Indian", "South Indian",
        "Street Food", "Continental", "Healthy", "Fast Food",
    ] | None = None


async def interpret_search(message: str) -> SearchHint | None:
    if settings.llm_provider not in {"openai", "openai-compatible"} or not (settings.llm_api_key and settings.llm_model):
        return None
    try:
        async with httpx.AsyncClient(timeout=8) as client:
            response = await client.post(
                f"{settings.llm_base_url.rstrip('/')}/chat/completions",
                headers={"Authorization": f"Bearer {settings.llm_api_key}"},
                json={
                    "model": settings.llm_model,
                    "response_format": {"type": "json_object"},
                    "messages": [
                        {"role": "system", "content": (
                            'Return JSON with "text" for an explicitly requested dish or restaurant name '
                            'and "cuisine" for an explicitly named cuisine. Set unknown values to null. '
                            'Do not infer constraints, select dishes, or take actions.'
                        )},
                        {"role": "user", "content": message},
                    ],
                },
            )
            response.raise_for_status()
            return SearchHint.model_validate_json(response.json()["choices"][0]["message"]["content"])
    except (httpx.HTTPError, ValueError, KeyError, TypeError, IndexError) as exc:
        logger.warning("Genie search provider failed (%s); using local interpretation", type(exc).__name__)
        return None
