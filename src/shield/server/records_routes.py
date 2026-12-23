# ruff: noqa: E501
"""Read-only API over the records database (owner key only).

No route returns a document number or notes: those stay in the encrypted
columns and come out only through ``shield records show --reveal`` on the
Mac. There are no write routes; documents are added on the Mac.
"""

from __future__ import annotations

import asyncio
from datetime import date
from typing import List, Optional

from fastapi import APIRouter, HTTPException, Query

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
