# ruff: noqa: E501
"""Ready to book: when a watched trip is worth booking now, which option to
book (nonstop first, your preferred airline when it costs little more), why,
links that open the search on your phone, and a short checklist.

SHIELD never books or pays: the links open Google Flights or the airline's
site, and you book there yourself. "I booked it" stops the price checks for
that break; "Not now" hides the card until the price drops further."""

from __future__ import annotations

import re
import urllib.parse
from dataclasses import dataclass, field
from datetime import date, timedelta
from typing import Any, Dict, List, Optional

from shield.planning import fares
from shield.planning.prefs import Travellers

PREFERRED_WITHIN = 0.10  # take your airline's nonstop if it costs at most 10% more
AGAIN_BELOW = 0.95       # after "Not now", show again once the price is 5% lower

# The airlines' own sites (opened on your phone; SHIELD sends nothing to them).
AIRLINE_SITES = {
    "jetblue": "https://www.jetblue.com", "united": "https://www.united.com", "american": "https://www.aa.com",
    "delta": "https://www.delta.com", "alaska": "https://www.alaskaair.com", "southwest": "https://www.southwest.com",
    "spirit": "https://www.spirit.com", "frontier": "https://www.flyfrontier.com", "hawaiian": "https://www.hawaiianairlines.com",
    "air canada": "https://www.aircanada.com", "aeromexico": "https://www.aeromexico.com", "copa": "https://www.copaair.com",
}


@dataclass
class Ready:
    watch: str
    brk_key: str
    brk_name: str
    place: str
    depart: date
    ret: date
    why: str          # why now, in one sentence
    tone: str         # good | closing | window
    choice: Dict[str, Any]
    label: str        # "Nonstop on JetBlue"
    others: List[str]
    links: List[Dict[str, str]]
    checklist: List[str]
    book_by: date
    seats: Optional[int] = None
    extra: List[str] = field(default_factory=list)

    def summary(self) -> str:
        each = f" (about {fares._money(round(self.choice['price'] / self.seats))} each)" if self.seats and self.seats > 1 else ""
        return (f"{self.label}: {fares._money(self.choice['price'])} for {'all ' + str(self.seats) if self.seats and self.seats > 1 else 'everyone'}"
                f"{each}, {fares._on(self.depart)} to {fares._on(self.ret)}.")


def decision(store: fares.FareStore, watch_id: str) -> str:
    """'' | 'booked' | 'dismissed:<price>'."""
    return store.meta(f"decision:{watch_id}")


def booked_place(store: fares.FareStore, brk_key: str) -> str:
    return store.meta(f"booked:{brk_key}")


def decide(store: fares.FareStore, watch: fares.Watch, state: str, price: Optional[int] = None) -> None:
    """state: booked | dismissed | undo."""
    if state == "booked":
        store.set_meta(f"decision:{watch.id}", "booked")
        store.set_meta(f"booked:{watch.brk.key}", watch.wish.place)
    elif state == "dismissed":
        store.set_meta(f"decision:{watch.id}", f"dismissed:{price or 0}")
    elif state == "undo":
        if booked_place(store, watch.brk.key).casefold() == watch.wish.place.casefold():
            store.set_meta(f"booked:{watch.brk.key}", "")
        store.set_meta(f"decision:{watch.id}", "")
    else:
        raise ValueError(f"Unknown choice {state!r}: booked, dismissed or undo.")


def _choose(picks: List[Dict[str, Any]]) -> Optional[tuple]:
    """(option, label, others): the cheapest nonstop, or your airline's nonstop when it's within 10%."""
    if not picks or picks[0].get("price") is None:
        return None
    best, rest = picks[0], [p for p in picks[1:] if p.get("price") is not None]
    choice, label = best, (f"Nonstop on {best['airline']}" if best["stops"] == 0 else f"{fares._stops(best['stops'])} on {best['airline']} (no nonstop)")
    if best["stops"] == 0:
        close = [p for p in rest if p["stops"] == 0 and p["price"] <= best["price"] * (1 + PREFERRED_WITHIN)
                 and not re.search(rf"\b{re.escape(p['who'].casefold())}\b", best["airline"].casefold())]
        if close:
            mine = min(close, key=lambda p: p["price"])
            choice, label = mine, f"Nonstop on {mine['who']}, your airline ({fares._money(mine['price'] - best['price'])} more than {best['airline']})"
    others = []
    if choice is not best:
        others.append(f"Cheapest nonstop: {best['airline']}, {fares._money(best['price'])}")
    c = best.get("cheaper")
    if c:
        others.append(f"With {fares._stops(c['stops'])} on {c['airline']}: {fares._money(c['price'])}, {fares._money(choice['price'] - c['price'])} less")
    for p in rest:
        if p is not choice and not re.search(rf"\b{re.escape(p['who'].casefold())}\b", choice.get("airline", "").casefold()):
            others.append(f"{p['who']}: {fares._money(p['price'])}, {fares._stops(p['stops'])}")
    return choice, label, others


def flights_link(watch: fares.Watch, travellers: Travellers, option: Dict[str, Any]) -> str:
    """A Google Flights search with the dates, everyone travelling, nonstop and the airline."""
    who = [f"{travellers.adults} adult{'s' * (travellers.adults != 1)}"]
    if travellers.children:
        who.append(f"{travellers.children} child{'ren' * (travellers.children != 1)}")
    if travellers.infants:
        who.append(f"{travellers.infants} infant{'s' * (travellers.infants != 1)} on lap")
    origin = option.get("from") or "/".join(watch.origins)
    q = (f"{'Nonstop flights' if option.get('stops') == 0 else 'Flights'} on {option.get('airline') or 'any airline'} "
         f"from {origin} to {'/'.join(watch.wish.airports)} on {watch.depart.isoformat()} returning {watch.ret.isoformat()} "
         f"for {' and '.join(who)}")
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q)


def airline_site(airline: str) -> Optional[Dict[str, str]]:
    name = airline.split(" + ")[0].casefold()
    for key, url in AIRLINE_SITES.items():
        if key in name:
            return {"label": f"Book on {url.split('www.')[-1]}", "url": url}
    return None


def checklist(watch: fares.Watch, travellers: Travellers, option: Dict[str, Any]) -> List[str]:
    out = []
    if watch.wish.abroad:
        out.append("Names exactly as on each passport; check passports and visas (see any document notes above).")
    else:
        out.append("Names exactly as on each ID. Adults need a REAL ID or passport at security.")
    if travellers.seats > 1:
        out.append(f"Choose seats together for all {travellers.seats} while booking (some fares assign them at check-in).")
    out.append("Avoid Basic Economy if plans might change: it usually can't be changed or refunded.")
    out.append("Check carry-on and checked-bag rules for the fare you pick.")
    if option.get("stops"):
        out.append("One booking for every flight, so a missed connection is the airline's to fix.")
    out.append("Then tap \"I booked it\": SHIELD stops checking prices for this break.")
    return out


def ready(watch: fares.Watch, advice: fares.Advice, store: fares.FareStore, travellers: Travellers, today: date) -> Optional[Ready]:
    """A card if this trip is worth booking now and you haven't booked or set it aside."""
    o = advice.latest
    if o is None or o.price is None or booked_place(store, watch.brk.key):
        return None
    rule = fares.rule_for(watch.brk.kind)
    opens = watch.depart - timedelta(days=rule["book_from"])
    closes = watch.depart - timedelta(days=rule["book_by"])
    mid = (o.typical_low + o.typical_high) / 2 if o.typical_low and o.typical_high else None
    if advice.status == "good":
        tone, why = "good", advice.headline.replace("Good time to book: ", "Good price: ")
    elif advice.status == "book now":
        tone, why = "closing", f"{(watch.depart - today).days} days to go: prices for school-break dates usually rise from here."
    elif opens <= today <= closes and mid is not None and o.price <= mid:
        tone, why = "window", f"In the best time to book, and {fares._money(o.price)} is on the low side of the usual {fares._money(o.typical_low)} to {fares._money(o.typical_high)}."
    else:
        return None
    state = decision(store, watch.id)
    if state.startswith("dismissed:"):
        try:
            if o.price > int(state.split(":", 1)[1]) * AGAIN_BELOW:
                return None
        except ValueError:
            return None
    picks = o.picks or [{"who": "Best price", "price": o.price, "airline": o.airline, "stops": o.stops, "cheaper": None}]
    chosen = _choose(picks)
    if chosen is None:
        return None
    choice, label, others = chosen
    links = [{"label": "Open in Google Flights", "url": flights_link(watch, travellers, choice)}]
    site = airline_site(choice.get("airline", ""))
    if site:
        links.append(site)
    return Ready(watch.id, watch.brk.key, watch.brk.name, watch.wish.place, watch.depart, watch.ret, why, tone, choice, label,
                 others, links, checklist(watch, travellers, choice), max(closes, today), o.seats or travellers.seats)


def as_dict(r: Ready) -> Dict[str, Any]:
    return {"watch": r.watch, "break_key": r.brk_key, "break_name": r.brk_name, "place": r.place,
            "depart": r.depart.isoformat(), "return": r.ret.isoformat(), "why": r.why, "tone": r.tone,
            "choice": r.choice, "label": r.label, "others": r.others, "links": r.links, "checklist": r.checklist,
            "book_by": r.book_by.isoformat(), "seats": r.seats, "summary": r.summary()}


def waiting(watch: fares.Watch, advice: fares.Advice, store: fares.FareStore, today: date) -> str:
    """Why a trip isn't ready yet, and what would make it ready: a target price and a date."""
    head = f"{watch.wish.place}, {watch.brk.name}"
    if booked_place(store, watch.brk.key):
        return f"{head}: booked ({booked_place(store, watch.brk.key)})."
    o = advice.latest
    rule = fares.rule_for(watch.brk.kind)
    opens = watch.depart - timedelta(days=rule["book_from"])
    closes = watch.depart - timedelta(days=rule["book_by"])
    if o is None or o.price is None:
        return f"{head}: {advice.headline}"
    now = f"{fares._money(o.price)} now"
    if o.picks and o.picks[0].get("price") is not None:
        now = f"{'nonstop' if o.picks[0]['stops'] == 0 else 'cheapest'} {fares._money(o.picks[0]['price'])} now"
    if decision(store, watch.id).startswith("dismissed:"):
        return f"{head}: {now}; you chose Not now, so the card returns if it drops 5% more."
    if o.typical_low and o.typical_high:
        mid = round((o.typical_low + o.typical_high) / 2)
        target = mid if opens <= today <= closes else o.typical_low
        what = (f"the middle of the usual {fares._money(o.typical_low)} to {fares._money(o.typical_high)}" if target == mid
                else f"below the usual {fares._money(o.typical_low)} to {fares._money(o.typical_high)}")
        price = f"if it drops to about {fares._money(target)} ({what})"
    else:
        price = "if it drops clearly below what SHIELD has seen"
    when = f"or from {fares._on(closes)}, when the booking window starts to close" if closes > today else "or now, as the window has closed"
    return f"{head}: {now}. A Ready to book card appears {price}, {when}."
