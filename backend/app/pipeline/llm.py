import base64
import json
from pathlib import Path
from typing import TypeVar

import httpx
from pydantic import BaseModel

from ..config import get_settings

T = TypeVar("T", bound=BaseModel)


class LlmError(RuntimeError):
    pass


async def chat_structured(
    schema: type[T],
    system: str,
    user: str,
    *,
    model: str | None = None,
    images: list[Path] | None = None,
    json_schema: dict | None = None,
) -> T:
    """Call Ollama /api/chat with a JSON Schema constrained output and validate the result."""
    settings = get_settings()
    message: dict = {"role": "user", "content": user}
    if images:
        message["images"] = [base64.b64encode(p.read_bytes()).decode() for p in images]
    payload = {
        "model": model or settings.llm_model,
        "messages": [{"role": "system", "content": system}, message],
        "format": json_schema or schema.model_json_schema(),
        "stream": False,
        "keep_alive": settings.llm_keep_alive,
        "think": False,
        "options": {"temperature": 0, "num_ctx": 16384},
    }
    try:
        async with httpx.AsyncClient(timeout=settings.llm_timeout) as client:
            resp = await client.post(f"{settings.ollama_url}/api/chat", json=payload)
            resp.raise_for_status()
    except httpx.HTTPError as exc:
        raise LlmError(f"Ollama request failed: {exc}") from exc
    content = resp.json()["message"]["content"]
    try:
        return schema.model_validate(json.loads(content))
    except (json.JSONDecodeError, ValueError) as exc:
        raise LlmError(f"Invalid LLM output: {content[:500]}") from exc


async def list_models() -> list[str]:
    settings = get_settings()
    async with httpx.AsyncClient(timeout=10) as client:
        resp = await client.get(f"{settings.ollama_url}/api/tags")
        resp.raise_for_status()
    return [m["name"] for m in resp.json()["models"]]
