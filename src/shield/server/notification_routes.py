"""Notifications on your devices.

    GET    /api/notifications                  public key, devices, settings
    POST   /api/notifications/devices          {subscription, name}: turn on
    POST   /api/notifications/devices/remove   {endpoint} or {id}: turn off
    POST   /api/notifications/test             send a test to every device

Behind your API key only: the lists key can't turn notifications on, so
family members never receive your approvals.
"""

from __future__ import annotations

from typing import Any, Dict

from fastapi import APIRouter, HTTPException
from fastapi.concurrency import run_in_threadpool
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/notifications", tags=["notifications"])


class Subscribe(BaseModel):
    subscription: Dict[str, Any]
    name: str = Field(default="", max_length=60)


class Unsubscribe(BaseModel):
    endpoint: str = Field(default="", max_length=2000)
    id: str = Field(default="", max_length=40)


def _settings() -> Dict[str, Any]:
    from shield.push.notify import _settings as load

    cfg = load()
    return {
        "enabled": bool(getattr(cfg, "enabled", True)),
        "approvals": bool(getattr(cfg, "approvals", True)),
        "briefing": bool(getattr(cfg, "briefing", True)),
        "details": bool(getattr(cfg, "details", True)),
    }


@router.get("")
async def overview(endpoint: str = "") -> Dict[str, Any]:
    from shield.push import devices
    from shield.push.webpush import PushError

    try:
        key = await run_in_threadpool(devices.public_key)
        problem = ""
    except (PushError, ImportError) as exc:
        key, problem = "", str(exc)
    return {
        "public_key": key,
        "problem": problem,
        "devices": [devices.public(d) for d in devices.devices()],
        "this_device": bool(endpoint) and devices.find(endpoint) is not None,
        "settings": _settings(),
    }


@router.post("/devices")
async def subscribe(body: Subscribe) -> Dict[str, Any]:
    from shield.push import devices
    from shield.push.webpush import PushError

    try:
        return await run_in_threadpool(devices.add, body.subscription, body.name)
    except PushError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/devices/remove")
async def unsubscribe(body: Unsubscribe) -> Dict[str, Any]:
    from shield.push import devices

    removed = await run_in_threadpool(devices.remove, body.id or body.endpoint)
    return {"removed": removed}


@router.post("/test")
async def test() -> Dict[str, Any]:
    from shield.push import devices
    from shield.push.notify import send_all

    if not devices.devices():
        raise HTTPException(status_code=422, detail="No device has notifications on.")
    message = {
        "title": "SHIELD",
        "body": "Notifications work. Sam will tell you when something needs you.",
        "url": "/settings",
        "tag": "test",
    }
    results = await run_in_threadpool(send_all, message)
    return {"results": results}
