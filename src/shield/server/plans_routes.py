# ruff: noqa: E501
"""The Plans page: school breaks, wishlist ideas, flight prices, when to book."""

from __future__ import annotations

import asyncio
from typing import List

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, Field

router = APIRouter(prefix="/api/plans", tags=["plans"])


@router.get("")
async def plans_overview() -> dict:
    from shield.planning.plans import overview

    return await asyncio.to_thread(overview)


class WishIn(BaseModel):
    place: str = Field(..., min_length=1, max_length=80)
    airport: List[str] = Field(default_factory=list, max_length=4)
    days: str = Field("", max_length=10)
    season: List[str] = Field(default_factory=list, max_length=7)
    country: str = Field("", max_length=60)
    notes: str = Field("", max_length=200)
    dates: str = Field("", max_length=40)
    flex: int = Field(0, ge=0, le=7)


def _edit(change) -> None:  # noqa: ANN001
    from shield.ontology import aboutfile
    from shield.ontology.importer import import_file

    text = aboutfile.read()
    aboutfile.write(change(text))
    import_file()


@router.post("/wishlist")
async def wishlist_add(body: WishIn) -> dict:
    from shield.planning.plans import overview
    from shield.planning.prefs import add_wish

    entry = {"place": body.place.strip(), "airport": [a.strip().upper() for a in body.airport if a.strip()],
             "days": body.days.strip(), "season": [s.strip().casefold() for s in body.season if s.strip()],
             "country": body.country.strip(), "notes": body.notes.strip().replace('"', "'"),
             "dates": body.dates.strip(), "flex": body.flex if body.dates.strip() else 0}
    if entry["dates"]:
        entry["days"], entry["season"] = "", []
    entry["place"] = entry["place"].replace('"', "'")
    try:
        await asyncio.to_thread(_edit, lambda text: add_wish(text, entry))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await asyncio.to_thread(overview)


@router.delete("/wishlist")
async def wishlist_remove(place: str = Query(..., min_length=1, max_length=80)) -> dict:
    from shield.planning.plans import overview
    from shield.planning.prefs import remove_wish

    try:
        await asyncio.to_thread(_edit, lambda text: remove_wish(text, place))
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await asyncio.to_thread(overview)


class DecisionIn(BaseModel):
    watch: str = Field(..., min_length=1, max_length=200)
    state: str = Field(..., pattern="^(booked|dismissed|undo)$")


def _decide(watch_id: str, state: str) -> None:
    from shield.planning import fares, plans, ready

    store = fares.FareStore()
    watch = plans.find_watch(watch_id, fare_store=store)
    if watch is None:
        raise ValueError("That trip isn't being watched any more.")
    history = store.history(watch.id)
    price = next((o.price for o in reversed(history) if o.price is not None), None)
    ready.decide(store, watch, state, price)


@router.post("/decision")
async def plans_decision(body: DecisionIn) -> dict:
    """"I booked it" (stops checks for that break), "Not now" (hides the card
    until the price drops further), or undo either."""
    from shield.planning.plans import overview

    try:
        await asyncio.to_thread(_decide, body.watch, body.state)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    if body.state == "booked":
        await asyncio.to_thread(_scan_quietly)  # the confirmation email may be in already
    return await asyncio.to_thread(overview)


def _scan_quietly() -> None:
    from shield.planning import trips

    try:
        trips.scan(days=14)
    except Exception:  # noqa: BLE001 - mail not readable here: the background loop tries again
        pass


@router.post("/trips/scan")
async def trips_scan() -> dict:
    """Read airline confirmations from the last 120 days now."""
    from shield.planning import trips
    from shield.planning.plans import overview

    found = await asyncio.to_thread(trips.scan)
    data = await asyncio.to_thread(overview)
    return {**data, "scan": {"found": len(found)}}


@router.post("/trips/{trip_id}/calendar")
async def trips_calendar(trip_id: str) -> dict:
    """One calendar entry per flight, each waiting for approval in Actions."""
    from shield.planning import trips

    trip = await asyncio.to_thread(lambda: trips.TripStore().get(trip_id))
    if trip is None or not trip.segments:
        raise HTTPException(status_code=404, detail="No flights for that trip.")
    try:
        ids = await asyncio.to_thread(trips.propose_calendar, trip)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {"actions": ids, "count": len(ids)}


@router.delete("/trips/{trip_id}")
async def trips_remove(trip_id: str) -> dict:
    """Remove a trip from SHIELD (a later scan won't bring it back)."""
    from shield.planning import trips
    from shield.planning.plans import overview

    if not await asyncio.to_thread(lambda: trips.TripStore().hide(trip_id)):
        raise HTTPException(status_code=404, detail="No such trip.")
    return await asyncio.to_thread(overview)


class DatesIn(BaseModel):
    watch: str = Field(..., min_length=1, max_length=200)


class UseDatesIn(DatesIn):
    depart: str = Field(..., pattern=r"^\d{4}-\d{2}-\d{2}$")
    ret: str = Field(..., alias="return", pattern=r"^\d{4}-\d{2}-\d{2}$")


def _watch_or_fail(watch_id: str, store):  # noqa: ANN001, ANN202
    from shield.planning import plans

    watch = plans.find_watch(watch_id, fare_store=store)
    if watch is None:
        raise ValueError("That trip isn't being watched any more.")
    return watch


def _try_dates(watch_id: str) -> dict:
    from datetime import date

    from shield.ontology.store import get_store
    from shield.planning import fares, prefs

    store = fares.FareStore()
    watch = _watch_or_fail(watch_id, store)
    about, today = get_store(), date.today()
    done = fares.check_dates(watch, prefs.travellers(about, today), prefs.airlines(about), store, today)
    return {"checked": len(done), "used": store.used_this_month(today), "budget": store.budget()}


@router.post("/dates")
async def plans_try_dates(body: DatesIn) -> dict:
    """Price up to 4 other date pairs inside the break (each is one search from the monthly budget)."""
    from shield.planning.plans import overview

    try:
        result = await asyncio.to_thread(_try_dates, body.watch)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {**(await asyncio.to_thread(overview)), "dates_check": result}


def _use_dates(watch_id: str, depart: str, ret: str) -> None:
    from datetime import date

    from shield.planning import fares

    store = fares.FareStore()
    watch = _watch_or_fail(watch_id, store)
    fares.choose_dates(store, watch.brk, watch.wish, date.fromisoformat(depart), date.fromisoformat(ret))


@router.post("/dates/use")
async def plans_use_dates(body: UseDatesIn) -> dict:
    """Watch these dates for the trip from now on (the default dates clear the choice)."""
    from shield.planning.plans import overview

    try:
        await asyncio.to_thread(_use_dates, body.watch, body.depart, body.ret)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await asyncio.to_thread(overview)


class MilesIn(BaseModel):
    watch: str = Field(..., min_length=1, max_length=200)
    airline: str = Field(..., pattern="^(united|american)$")
    miles: int = Field(..., ge=0, le=1_000_000)
    taxes: float = Field(0.0, ge=0, le=5_000)


def _note_miles(body: MilesIn) -> None:
    from shield.planning import fares, miles

    store = fares.FareStore()
    watch = _watch_or_fail(body.watch, store)
    miles.record(store, watch, body.airline, body.miles, body.taxes)


@router.post("/miles")
async def plans_miles(body: MilesIn) -> dict:
    """Note the award price seen on united.com or aa.com (miles and taxes for one person, round trip)."""
    from shield.planning.plans import overview

    try:
        await asyncio.to_thread(_note_miles, body)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await asyncio.to_thread(overview)


class CheckIn(BaseModel):
    watch: str = Field("", max_length=200)  # empty: every trip being watched


def _check(watch_id: str) -> dict:
    from datetime import date

    from shield.ontology.store import get_store
    from shield.planning import breaks, fares, prefs

    store = fares.FareStore()
    about, today = get_store(), date.today()
    travellers, airlines = prefs.travellers(about, today), prefs.airlines(about)
    if watch_id:
        watch = _watch_or_fail(watch_id, store)
        obs = fares.check_now(watch, travellers, airlines, store, today)
        return {"checked": 1, "error": obs.error, "used": store.used_this_month(today), "budget": store.budget()}
    if not fares.get_key():
        raise ValueError("Price checks are off: add a flight-price key on the Mac with shield plan key.")
    watch_list = fares.watches(breaks.find(about, today), prefs.wishes(), prefs.home_airports(about), store)
    if store.used_this_month(today) >= store.budget():
        raise ValueError("No searches left this month (shield plan budget to raise it).")
    done = fares.check(watch_list, travellers, airlines, store, today, every=True)
    waiting = len([w for w in watch_list if (w.depart - today).days > fares.rule_for(w.brk.kind)["watch_from"]])
    return {"checked": len(done), "errors": sum(1 for _, o in done if o.error), "later": waiting,
            "used": store.used_this_month(today), "budget": store.budget()}


@router.post("/check")
async def plans_check(body: CheckIn) -> dict:
    """Check flight prices now: one trip (one search), or every trip being watched."""
    from shield.planning.plans import overview

    try:
        result = await asyncio.to_thread(_check, body.watch)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return {**(await asyncio.to_thread(overview)), "check": result}


class BookedIn(BaseModel):
    key: str = Field(..., min_length=1, max_length=200)
    place: str = Field("", max_length=80)  # empty: not booked any more


def _set_booked(key: str, place: str) -> None:
    from shield.planning import fares
    from shield.planning.plans import build

    if not any(p.brk.key == key for p in build()["plans"]):
        raise ValueError("That break isn't on your plans any more.")
    fares.FareStore().set_meta(f"booked:{key}", place.strip().replace("\n", " "))


@router.post("/booked")
async def plans_booked(body: BookedIn) -> dict:
    """Mark a break or trip booked by hand (when the booking email can't be read), or undo it."""
    from shield.planning.plans import overview

    try:
        await asyncio.to_thread(_set_booked, body.key, body.place)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc))
    return await asyncio.to_thread(overview)
