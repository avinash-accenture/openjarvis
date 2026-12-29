# ruff: noqa: E501
"""Read-only API over the records database (owner key only).

No route returns a document number or notes: those stay in the encrypted
columns and come out only through ``shield records show --reveal`` on the
Mac. Documents are added on the Mac; the one write route marks a green card
checklist item (ready, todo, not needed), which holds no document data.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/records", tags=["records"])


def _store():
    from shield.records.store import get_records

    return get_records()


@router.get("/documents")
async def documents() -> dict:
    docs = await asyncio.to_thread(lambda: _store().documents())
    return {"documents": [d.to_dict() for d in docs]}


@router.get("/due")
async def due(months: int = Query(6, ge=0, le=36)) -> dict:
    from shield.records.rules import due as find

    items = await asyncio.to_thread(find, _store(), date.today(), months)
    return {"months": months, "due": [i.to_dict() for i in items]}


@router.get("/trip")
async def trip(start: str, end: str, to: str = "", who: Optional[List[str]] = Query(None)) -> dict:
    from shield.records.rules import trip_check

    try:
        s, e = date.fromisoformat(start), date.fromisoformat(end)
        issues = await asyncio.to_thread(trip_check, _store(), s, e, to, who)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"start": start, "end": end, "to": to, "ok": not any(i.level == "blocker" for i in issues),
            "issues": [i.to_dict() for i in issues],
            "note": "Dates on file compared with common rules; not legal advice."}


@router.get("/windows")
async def windows() -> dict:
    from shield.records.rules import travel_windows

    return {"today": date.today().isoformat(),
            "windows": await asyncio.to_thread(travel_windows, _store(), date.today())}


@router.get("/green-card")
async def green_card(months: int = Query(12, ge=2, le=60)) -> dict:
    """The green card page: I-140s (no receipt number), the designated Visa
    Bulletin charts, cutoff history and pace, and the I-485 checklist."""
    from shield.chief.i485 import overview

    return await asyncio.to_thread(overview, date.today(), None, None, None, months)


class ChecklistMark(BaseModel):
    whose: str = Field(..., min_length=1, max_length=80)
    item: str = Field(..., min_length=1, max_length=60)
    status: str = Field(..., pattern="^(ready|todo|not needed)$")


@router.post("/green-card/checklist")
async def green_card_mark(body: ChecklistMark) -> dict:
    from shield.chief.i485 import mark, overview
    from shield.records.store import RecordsError

    try:
        await asyncio.to_thread(mark, body.item, body.whose, body.status)
    except (ValueError, RecordsError) as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await asyncio.to_thread(overview, date.today())
