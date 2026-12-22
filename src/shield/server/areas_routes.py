"""Life areas for the app's Areas page.

Behind the server's API key like every /api route. Read on the Mac from
about-me, the calendar and mail; nothing is sent anywhere.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any, Dict

from fastapi import APIRouter, HTTPException

router = APIRouter(prefix="/api/areas", tags=["areas"])


def _today():
    from shield.tools.personal_data import today_local

    return today_local()


def _store():
    from shield.ontology.live import refresh
    from shield.ontology.store import get_store

    refresh(notify=False)
    return get_store()


@router.get("")
async def list_areas(days: int = 7) -> Dict[str, Any]:
    from shield.ontology.areas import all_areas

    days = max(0, min(days, 31))
    today = _today()
    store = _store()
    return {
        "today": today.isoformat(),
        "days": days,
        "about_me": bool(store.entities()),
        "areas": all_areas(today, today + timedelta(days=days), store),
    }


@router.get("/{name}")
async def one_area(name: str, days: int = 14) -> Dict[str, Any]:
    from shield.ontology.areas import find_area, overview

    store = _store()
    area = find_area(name, store)
    if area is None:
        raise HTTPException(status_code=404, detail=f"No area called {name!r}.")
    days = max(0, min(days, 31))
    today = _today()
    view = overview(area, today, today + timedelta(days=days), store, today)
    return {"today": today.isoformat(), "days": days, **view.to_dict(store)}
