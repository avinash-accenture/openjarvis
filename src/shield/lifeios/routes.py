"""Life IOS routes. Mounted under /api, so SHIELD's API key is required."""

from __future__ import annotations

import asyncio
from typing import Literal

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, Field

from shield.core.types import Message, Role

router = APIRouter(prefix="/api/lifeios", tags=["lifeios"])


class InferRequest(BaseModel):
    task: Literal["classify", "extract", "redact", "summarize"]
    system: str = Field(..., min_length=1, max_length=8_000)
    user: str = Field(..., min_length=1, max_length=32_000)
    max_tokens: int = Field(1024, ge=1, le=4096)
    temperature: float = Field(0.0, ge=0.0, le=1.0)


@router.post("/infer")
async def infer(body: InferRequest, request: Request) -> dict:
    """One plain call to the local model: no agent, no tools, no memory context.

    SHIELD's local-only policy still applies, because ``app.state.engine`` can
    only be a local engine while it is on.
    """
    engine = getattr(request.app.state, "engine", None)
    model = getattr(request.app.state, "model", None)
    if engine is None or not model:
        raise HTTPException(status_code=503, detail="No local engine is configured.")
    messages = [
        Message(role=Role.SYSTEM, content=body.system),
        Message(role=Role.USER, content=body.user),
    ]
    try:
        out = await asyncio.to_thread(
            engine.generate,
            messages,
            model=model,
            temperature=body.temperature,
            max_tokens=body.max_tokens,
        )
    except Exception as exc:  # noqa: BLE001
        raise HTTPException(status_code=502, detail=f"Local model failed: {exc}")
    return {
        "task": body.task,
        "model": model,
        "content": (out or {}).get("content", "") or "",
        "usage": (out or {}).get("usage", {}) or {},
    }
