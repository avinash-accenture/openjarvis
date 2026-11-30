"""Approve, cancel and review proposed actions (Phase 5).

These endpoints sit behind the server's API key, like every /api route.
The assistant has no way to call them: it has no HTTP tool, and approval
is not one of its tools. Approving requires the action's content hash, so
the approval applies to exactly what the user was shown.
"""

from __future__ import annotations

from typing import Any, Dict, List, Optional

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field
from starlette.concurrency import run_in_threadpool

router = APIRouter(prefix="/api/actions", tags=["actions"])

_STATUS_GROUPS = {
    "open": ["pending", "failed"],
    "pending": ["pending"],
    "done": ["done"],
    "closed": ["done", "cancelled", "expired", "unknown"],
}


class ApproveRequest(BaseModel):
    payload_hash: str = Field(..., min_length=64, max_length=64)


def _store():
    from shield.actions.store import get_store

    return get_store()


@router.get("")
async def list_actions(status: Optional[str] = "open", limit: int = 50) -> Dict:
    statuses: Optional[List[str]] = _STATUS_GROUPS.get(status or "", None)
    if status not in (None, "", "all") and statuses is None:
        statuses = [status]
    actions = _store().list(statuses, limit=max(1, min(limit, 200)))
    return {"actions": [a.to_dict() for a in actions]}


@router.get("/{action_id}")
async def get_action(action_id: str) -> Dict[str, Any]:
    action = _store().get(action_id)
    if action is None:
        raise HTTPException(status_code=404, detail="No such action.")
    return action.to_dict()


@router.post("/{action_id}/approve")
async def approve_action(action_id: str, body: ApproveRequest) -> Dict[str, Any]:
    from shield.actions.execute import execute
    from shield.actions.store import ActionError

    try:
        action = await run_in_threadpool(
            _store().approve, action_id, body.payload_hash, execute, "user:app"
        )
    except ActionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return action.to_dict()


@router.post("/{action_id}/cancel")
async def cancel_action(action_id: str) -> Dict[str, Any]:
    from shield.actions.store import ActionError

    try:
        action = _store().cancel(action_id, actor="user:app")
    except ActionError as exc:
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    return action.to_dict()
