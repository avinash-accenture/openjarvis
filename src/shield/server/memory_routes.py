"""Inspect and control what SHIELD remembers (Phase 6).

Behind the server's API key like every /api route. Anything added here
comes from the user, so it is trusted (active) straight away.
"""

from __future__ import annotations

from typing import Any, Dict, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/memories", tags=["memories"])


class NewMemory(BaseModel):
    text: str = Field(..., min_length=1, max_length=500)
    category: str = ""


class EditMemory(BaseModel):
    text: Optional[str] = Field(default=None, max_length=500)
    category: Optional[str] = None
    pinned: Optional[bool] = None


def _store():
    from shield.personal_memory import get_store

    return get_store()


def _refused(exc: Exception) -> HTTPException:
    return HTTPException(status_code=422, detail=str(exc))


@router.get("")
async def list_memories(q: str = "", status: str = "", limit: int = 200) -> Dict:
    store = _store()
    if q.strip():
        items = store.search(q, limit=min(limit, 50), include_suggested=True)
    else:
        items = store.list(status or None, limit=max(1, min(limit, 500)))
    return {"memories": [m.to_dict() for m in items]}


@router.post("")
async def add_memory(body: NewMemory) -> Dict[str, Any]:
    from shield.personal_memory import MemoryRefused

    try:
        memory = _store().add(
            body.text,
            source="you",
            trusted=True,
            category=body.category,
            provenance={"channel": "app"},
        )
    except MemoryRefused as exc:
        raise _refused(exc) from exc
    return memory.to_dict()


@router.patch("/{memory_id}")
async def edit_memory(memory_id: int, body: EditMemory) -> Dict[str, Any]:
    from shield.personal_memory import MemoryRefused

    store = _store()
    if store.get(memory_id) is None:
        raise HTTPException(status_code=404, detail="No such memory.")
    try:
        if body.text is not None:
            store.update(
                memory_id, body.text, source="you", category=body.category or ""
            )
        if body.pinned is not None:
            store.set_pinned(memory_id, body.pinned)
    except MemoryRefused as exc:
        raise _refused(exc) from exc
    return store.get(memory_id).to_dict()  # type: ignore[union-attr]


@router.post("/{memory_id}/accept")
async def accept_memory(memory_id: int) -> Dict[str, Any]:
    from shield.personal_memory import MemoryRefused

    try:
        return _store().accept(memory_id).to_dict()
    except MemoryRefused as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc


@router.delete("/{memory_id}")
async def delete_memory(memory_id: int) -> Dict[str, Any]:
    from shield.personal_memory import MemoryRefused

    try:
        _store().delete(memory_id, source="you")
    except MemoryRefused as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    return {"deleted": memory_id}
