# ruff: noqa: E501
"""The Chief of Staff's plans: for each upcoming break, which wishlist
places suit it, the trip dates, the flight-price advice, and a document
check for trips abroad."""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Callable, Dict, List, Optional

from shield.planning import breaks as breaks_mod
from shield.planning import fares, prefs
from shield.planning import miles as miles_mod

logger = logging.getLogger(__name__)


@dataclass
class Idea:
    wish: prefs.Wish
    depart: date
    ret: date
    advice: Optional[fares.Advice] = None
    link: str = ""
    issues: List[str] = field(default_factory=list)
    watch: Optional[fares.Watch] = None
    ready: Optional[Any] = None  # ready.Ready
    booked: bool = False

    @property
    def days(self) -> int:
        return (self.ret - self.depart).days + 1


@dataclass
class Plan:
    brk: breaks_mod.Break
    ideas: List[Idea]
    weeks_away: int
    booked: str = ""  # the place booked for this break


def _store() -> Any:
    from shield.ontology.store import get_store

    return get_store()


def _trip_issues(wish: prefs.Wish, depart: date, ret: date, today: date) -> List[str]:
    if not wish.abroad:
        return []
    try:
        from shield.records.rules import trip_check
        from shield.records.store import exists, get_records

        if not exists():
            return ["Trip abroad: add passports and visas to records for a document check (shield records add)."]
        return [f"{i.whose}: {i.text}" for i in trip_check(get_records(), depart, ret, wish.country, today=today)
                if i.level in ("blocker", "warning")]
    except Exception:  # noqa: BLE001 - the plan is still useful without it
        logger.debug("trip check failed", exc_info=True)
        return []


def build(today: Optional[date] = None, store: Any = None, about_text: Optional[str] = None,
          fare_store: Optional[fares.FareStore] = None, horizon: int = 400, events: Optional[List[Any]] = None) -> Dict[str, Any]:
    """Everything the planner knows: breaks, ideas per break, preferences."""
    today = today or date.today()
    store = store if store is not None else _store()
    fare_store = fare_store or fares.FareStore()
    wishes = prefs.wishes(about_text)
    origins = prefs.home_airports(store)
    found = breaks_mod.find(store, today, horizon=horizon, events=events, wishlist=wishes)
    watch_by = {(w.brk.key, w.wish.place): w for w in fares.watches(found, wishes, origins, fare_store)}
    travellers = prefs.travellers(store, today)
    from shield.planning import ready as ready_mod

    found = _fold_booked_trips(found, fare_store)
    plans = []
    for brk in found:
        ideas = []
        for wish in [w for w in wishes if w.suits(brk.kind, brk.days)]:
            watch = watch_by.get((brk.key, wish.place))
            depart, ret = fares.trip_dates(brk, wish, fare_store)
            idea = Idea(wish, depart, ret, issues=_trip_issues(wish, depart, ret, today))
            if watch is not None:
                idea.watch = watch
                idea.advice = fares.advise(watch, fare_store.history(watch.id), today)
                idea.link = fares._search_link(watch)
                idea.booked = ready_mod.decision(fare_store, watch.id) == "booked"
                idea.ready = ready_mod.ready(watch, idea.advice, fare_store, travellers, today)
            ideas.append(idea)
        plans.append(Plan(brk, ideas, max(0, (brk.start - today).days // 7), ready_mod.booked_place(fare_store, brk.key)))
    return {"today": today, "plans": plans, "wishes": wishes, "airports": origins, "airlines": prefs.airlines(store),
            "travellers": travellers, "children": [c.name for c in breaks_mod.school_children(store)],
            "key": bool(fares.get_key()), "budget": fare_store.budget(), "used": fare_store.used_this_month(today)}


def _fold_booked_trips(found: List[Any], fare_store: fares.FareStore) -> List[Any]:
    """A booked trip on your own dates that falls in a school break shows on that break's card
    ("Booked: Las Vegas") instead of as a card of its own."""
    def booked(b: Any) -> bool:
        return bool(fare_store.meta(f"booked:{b.key}"))

    school = [b for b in found if not b.is_trip and booked(b)]
    return [b for b in found
            if not (b.is_trip and booked(b) and any(s.start <= b.end and b.start <= s.end for s in school))]


def lines(data: Dict[str, Any], limit: int = 0) -> List[str]:
    """The plans, in words (for `shield plan` and Sam)."""
    out: List[str] = []
    if not data["children"]:
        return ["No school calendar found: on the school in about-me, add calendar = \"<its name in the Calendar app>\"."]
    plans = data["plans"][:limit] if limit else data["plans"]
    if not plans:
        return ["No breaks of 3 days or more found on the school calendar in the next 13 months."]
    for plan in plans:
        brk = plan.brk
        away = "now" if brk.start <= data["today"] else (f"in {plan.weeks_away} weeks" if plan.weeks_away else "this week")
        out.append(f"{brk.text()}, {away}.")
        if not plan.ideas:
            out.append("  No wishlist place suits this break yet (shield plan wish add ...).")
        for idea in plan.ideas:
            how = f"fly {'/'.join(data['airports']) or '?'} to {'/'.join(idea.wish.airports)}" if idea.wish.flies else "drive"
            out.append(f"  {idea.wish.place}: {idea.days} days, {fares._on(idea.depart)} to {fares._on(idea.ret)}, {how}.")
            if idea.advice:
                out.append(f"    {idea.advice.headline}")
                out.extend(f"    {d}." for d in idea.advice.details)
                out.append(f"    {idea.advice.window}.")
            elif idea.wish.flies and not data["airports"]:
                out.append("    Add your home airport to check prices: shield plan airports EWR")
            out.extend(f"    Documents: {i}" for i in idea.issues)
    return out


DROP = 0.05  # a fall of 5% or more since the check before is worth saying
MAX_BRIEFING = 3


def _best_price(obs: fares.Observation) -> Optional[int]:
    """The price SHIELD leads with: the nonstop-first pick, else the cheapest."""
    if obs.picks and obs.picks[0].get("price") is not None:
        return int(obs.picks[0]["price"])
    return obs.price


def _for(brk: breaks_mod.Break) -> str:
    if brk.is_trip:
        return f"your {fares._on(brk.preferred[0] if brk.preferred else brk.start)} trip"
    return brk.name


def briefing_lines(today: Optional[date] = None, data: Optional[Dict[str, Any]] = None,
                   fare_store: Optional[fares.FareStore] = None, remember: bool = False) -> List[str]:
    """Flight deals for the morning briefing, at most three, soonest trips first:
    a price drop since the check before (checked since yesterday), a trip that's
    a good buy now (said once per price), or its best time to book opening."""
    today = today or date.today()
    fare_store = fare_store or fares.FareStore()
    data = data or build(today, fare_store=fare_store)
    seats = data["travellers"].seats
    everyone = f"for all {seats}" if seats > 1 else "round trip"
    out: List[str] = []
    for plan in data["plans"]:
        if plan.booked:
            continue
        for idea in plan.ideas:
            if idea.watch is None or idea.booked or len(out) >= MAX_BRIEFING:
                continue
            brk, place = plan.brk, idea.wish.place
            good = [o for o in fare_store.history(idea.watch.id) if not o.error and _best_price(o) is not None]
            latest = good[-1] if good else None
            fresh = latest is not None and latest.checked_at[:10] >= (today - timedelta(days=1)).isoformat()
            sentence = ""
            if fresh and len(good) >= 2:
                now_p, before = _best_price(latest), _best_price(good[-2])
                if before and now_p <= before * (1 - DROP):
                    lowest = now_p <= min(_best_price(o) for o in good)
                    sentence = (f"Flights to {place} for {_for(brk)} dropped to {fares._money(now_p)} {everyone}, "
                                f"from {fares._money(before)}{', the lowest SHIELD has seen' if lowest else ''}.")
            if idea.ready is not None:
                r = idea.ready
                price = r.choice.get("price")
                mark = f"ready:{price}"
                said = fare_store.meta(f"briefed:{idea.watch.id}") == mark
                if sentence:
                    sentence += f" {r.why.rstrip('.')}: {r.label.lower() if r.label else 'book'} on the Plans page."
                elif not said:
                    sentence = (f"Good time to book {place} for {_for(brk)}: {r.label.lower()}, {fares._money(price)} {everyone}. "
                                f"Book by {fares._on(r.book_by)}.")
                if sentence and remember:
                    fare_store.set_meta(f"briefed:{idea.watch.id}", mark)
            if not sentence:
                opens = brk.start - timedelta(days=fares.rule_for(brk.kind)["book_from"])
                closes = brk.start - timedelta(days=fares.rule_for(brk.kind)["book_by"])
                if opens in (today, today - timedelta(days=1)):
                    price = f" Latest price: {fares._money(_best_price(latest))} {everyone}." if latest else ""
                    sentence = (f"The best time to book {place} for {_for(brk)} starts "
                                f"{'today' if opens == today else 'now'} and runs to {fares._on(closes)}.{price}")
            if sentence:
                out.append(sentence)
    return out


def tick(today: Optional[date] = None, get: Optional[fares.Fetcher] = None, push: Optional[Callable[[str, str, str], None]] = None) -> int:
    """From SHIELD's background loop: check due prices (within budget), notify once per good price."""
    today = today or date.today()
    fare_store = fares.FareStore()
    if not fares.get_key() or not fares.tick_due(fare_store):
        return 0
    store = _store()
    found = breaks_mod.find(store, today)
    watch_list = fares.watches(found, prefs.wishes(), prefs.home_airports(store))
    fares.check(watch_list, prefs.travellers(store, today), prefs.airlines(store), fare_store, today)
    push = push or _push
    from shield.planning import ready as ready_mod

    travellers = prefs.travellers(store, today)
    sent = 0
    for watch, advice in fares.alerts(watch_list, fare_store, today):
        card = ready_mod.ready(watch, advice, fare_store, travellers, today)
        if card is None:  # booked or set aside
            continue
        # Nothing about the trip on the lock screen: where and when stay in the app.
        push("Ready to book a school-break trip",
             "A good time to book a trip on your wishlist. Open Plans in SHIELD to see it.", f"fare:{watch.id}")
        sent += 1
    return sent


def _push(title: str, body: str, tag: str, url: str = "/plans") -> None:
    try:
        from shield.push import devices
        from shield.push.notify import send_all

        if devices.devices():
            send_all({"title": title, "body": body, "url": url, "tag": tag}, topic="reminders", urgency="normal")
    except Exception:  # noqa: BLE001
        logger.debug("plan push failed", exc_info=True)


def next_break_answer(today: Optional[date] = None) -> str:
    data = build(today)
    return " ".join(lines(data, limit=1))




# ---------------------------------------------------------------------------
# The Plans page in the app
# ---------------------------------------------------------------------------


def _trips(today: date) -> List[Dict[str, Any]]:
    try:
        from shield.planning import trips

        store = trips.TripStore()
        home = trips._home_airports()
        return [trips.as_dict(t, today, home, store.drive_minutes()) for t in trips.upcoming(store, today)]
    except Exception:  # noqa: BLE001 - the page still works without trips
        logger.debug("trips failed", exc_info=True)
        return []


def ready_as_dict(card: Any) -> Dict[str, Any]:
    from shield.planning.ready import as_dict

    return as_dict(card)


def find_watch(watch_id: str, today: Optional[date] = None, **kwargs: Any) -> Optional[fares.Watch]:
    """The watched trip with this id, among the upcoming breaks."""
    data = build(today, **kwargs)
    for plan in data["plans"]:
        for idea in plan.ideas:
            if idea.watch is not None and idea.watch.id == watch_id:
                return idea.watch
    return None


def _advice_dict(a: Optional[fares.Advice]) -> Optional[Dict[str, Any]]:
    if a is None:
        return None
    o = a.latest
    return {
        "status": a.status, "headline": a.headline, "window": a.window, "details": a.details, "lowest": a.lowest,
        "price": o.price if o else None, "airline": o.airline if o else "", "stops": o.stops if o else None,
        "typical_low": o.typical_low if o else None, "typical_high": o.typical_high if o else None,
        "preferred_price": o.preferred_price if o else None, "preferred_airline": o.preferred_airline if o else "",
        "checked_at": o.checked_at if o else "",
        "picks": (o.picks or _old_picks(o)) if o else [], "seats": o.seats if o else None,
    }


def _old_picks(o: fares.Observation) -> List[Dict[str, Any]]:
    """Checks stored before picks were kept: the best price and the preferred airline's."""
    if o.price is None:
        return []
    out = [{"who": "Best price", "price": o.price, "airline": o.airline, "stops": o.stops, "cheaper": None}]
    if o.preferred_price is not None and o.preferred_airline:
        out.append({"who": o.preferred_airline, "price": o.preferred_price, "airline": o.preferred_airline, "stops": None, "cheaper": None})
    return out


def overview(today: Optional[date] = None, **kwargs: Any) -> Dict[str, Any]:
    """Everything the Plans page shows, as plain data (no names of people)."""
    fare_store = kwargs.setdefault("fare_store", None) or fares.FareStore()
    kwargs["fare_store"] = fare_store
    data = build(today, **kwargs)
    today = data["today"]
    t = data["travellers"]
    out_plans = []
    for plan in data["plans"]:
        b = plan.brk
        rule = fares.rule_for(b.kind)
        out_plans.append({
            "key": b.key, "name": b.name, "kind": b.kind, "start": b.start.isoformat(), "end": b.end.isoformat(),
            "days": b.days, "estimated": b.estimated, "days_away": (b.start - today).days, "now": b.start <= today <= b.end,
            "booked": plan.booked, "trip": b.is_trip,
            "preferred": [d.isoformat() for d in b.preferred] if b.preferred else [],
            "book_from": (b.start - timedelta(days=rule["book_from"])).isoformat(),
            "book_by": (b.start - timedelta(days=rule["book_by"])).isoformat(),
            "ideas": [{
                "place": i.wish.place, "airports": i.wish.airports, "flies": i.wish.flies, "abroad": i.wish.abroad,
                "country": i.wish.country, "depart": i.depart.isoformat(), "return": i.ret.isoformat(), "days": i.days,
                "advice": _advice_dict(i.advice), "link": i.link, "issues": i.issues, "notes": i.wish.notes,
                "watch": i.watch.id if i.watch else "", "booked": i.booked,
                "dates": fares.date_results(i.watch, fare_store, today) if i.watch else [],
                "chosen_dates": bool(i.watch) and (i.depart, i.ret) != fares.default_dates(b, i.wish),
                "miles": miles_mod.options(i.watch, t, fare_store) if i.watch else [],
            } for i in plan.ideas],
        })
    return {
        "today": today.isoformat(),
        "school_calendar": bool(data["children"]),
        "airports": data["airports"], "airlines": data["airlines"],
        "travellers": {"adults": t.adults, "children": t.children, "infants": t.infants, "text": t.text()},
        "prices_on": data["key"], "budget": data["budget"], "used": data["used"],
        "plans": out_plans,
        "trips": _trips(today),
        "ready": [ready_as_dict(i.ready) for plan in data["plans"] for i in plan.ideas if i.ready is not None],
        "wishlist": [{"place": w.place, "airports": w.airports, "country": w.country, "min_days": w.min_days,
                      "dates": [w.depart.isoformat(), w.ret.isoformat()] if w.dated else [], "flex": w.flex,
                      "max_days": w.max_days, "seasons": w.seasons, "notes": w.notes} for w in data["wishes"]],
        "seasons": [s for s in prefs.SEASONS],
        "note": "Read on your Mac from the school calendar, your about-me wishlist and stored price checks. "
                "Booking windows are SHIELD's rules of thumb, not official figures. Nothing is booked.",
    }
