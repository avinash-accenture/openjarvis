# ruff: noqa: E501
"""Paying with miles: United MileagePlus and American AAdvantage.

No airline offers an API for award prices, and SHIELD doesn't scrape
airline sites. So for each watched trip SHIELD gives a ready award search
on united.com and aa.com (dates, airports and everyone travelling filled
in; you're signed in there, not here), you note the miles price you see,
and SHIELD compares it with that airline's cash price from the same
trip's price checks: how many cents each mile is worth, and whether to
pay with miles or cash.

Nothing here goes out over the network. The miles you enter are kept in
fares.db on the Mac, with the trip.
"""

from __future__ import annotations

import json
import urllib.parse
from datetime import datetime
from typing import Any, Dict, List, Optional

from shield.planning import fares
from shield.planning.prefs import Travellers

PROGRAMS = {
    "united": {"airline": "United", "program": "MileagePlus"},
    "american": {"airline": "American", "program": "AAdvantage"},
}

# Rules of thumb for what a mile is worth, in cents. Above GOOD: a good use
# of miles; below POOR: pay cash and keep the miles.
GOOD_CENTS = 1.3
POOR_CENTS = 1.0


def program(name: str) -> str:
    key = name.strip().casefold()
    for k, v in PROGRAMS.items():
        if key in (k, v["airline"].casefold(), v["program"].casefold()) or key.startswith(k[:3]):
            return k
    raise ValueError(f"Miles are checked for United and American only, not {name!r}.")


def award_link(airline: str, watch: fares.Watch, travellers: Travellers) -> str:
    """An award (miles) search on the airline's own site, round trip, everyone travelling."""
    origin = watch.origins[0] if watch.origins else ""
    dest = watch.wish.airports[0] if watch.wish.airports else ""
    dep, ret = watch.depart.isoformat(), watch.ret.isoformat()
    if airline == "united":
        q = {"f": origin, "t": dest, "d": dep, "r": ret, "sc": "7,7", "at": "1", "tqp": "A", "clm": "7",
             "px": f"{travellers.adults},0,0,0,{travellers.children},0,0,{travellers.infants}", "taxng": "1",
             "newHP": "True", "st": "bestmatches"}
        return "https://www.united.com/en/us/fsr/choose-flights?" + urllib.parse.urlencode(q)
    slices = [{"orig": origin, "origNearby": False, "dest": dest, "destNearby": False, "date": dep},
              {"orig": dest, "origNearby": False, "dest": origin, "destNearby": False, "date": ret}]
    q = {"locale": "en_US", "pax": str(travellers.seats), "adult": str(travellers.adults),
         "child": str(travellers.children), "type": "RoundTrip", "searchType": "Award", "cabin": "",
         "carriers": "ALL", "travelType": "personal", "slices": json.dumps(slices, separators=(",", ":"))}
    return "https://www.aa.com/booking/search?" + urllib.parse.urlencode(q)


def _key(watch: fares.Watch, airline: str) -> str:
    return f"miles:{watch.id}:{airline}"


def record(store: fares.FareStore, watch: fares.Watch, airline: str, miles_each: int, taxes_each: float = 0.0,
           now: Optional[datetime] = None) -> None:
    """Note the round-trip award price seen for one traveller (0 miles clears it)."""
    airline = program(airline)
    if miles_each < 0 or miles_each > 1_000_000 or taxes_each < 0 or taxes_each > 5_000:
        raise ValueError("That doesn't look like a round-trip award price for one person.")
    if miles_each == 0:
        store.set_meta(_key(watch, airline), "")
        return
    store.set_meta(_key(watch, airline), json.dumps({
        "miles": int(miles_each), "taxes": round(float(taxes_each), 2),
        "at": (now or datetime.now()).isoformat(timespec="seconds")}))


def _cash(obs: Optional[fares.Observation], airline: str) -> Optional[Dict[str, Any]]:
    """That airline's cash price for everyone, from the latest check (its nonstop first)."""
    if obs is None or obs.error:
        return None
    name = PROGRAMS[airline]["airline"].casefold()
    for pick in obs.picks:
        if pick.get("price") is not None and name in str(pick.get("airline", "")).casefold() and "+" not in str(pick.get("airline", "")):
            return {"price": pick["price"], "stops": pick.get("stops")}
    return None


def verdict(cents: float) -> str:
    if cents >= GOOD_CENTS:
        return "miles"
    if cents < POOR_CENTS:
        return "cash"
    return "either"


def options(watch: fares.Watch, travellers: Travellers, store: fares.FareStore,
            obs: Optional[fares.Observation] = None) -> List[Dict[str, Any]]:
    """For United and American: the award search link, the miles you noted, the cash price, and the value."""
    if obs is None:
        history = store.history(watch.id)
        obs = next((o for o in reversed(history) if not o.error), None)
    seats = max(1, travellers.seats)
    out = []
    for airline, info in PROGRAMS.items():
        row: Dict[str, Any] = {"airline": info["airline"], "program": info["program"], "key": airline,
                               "link": award_link(airline, watch, travellers), "seats": seats,
                               "miles_each": None, "taxes_each": None, "miles": None, "taxes": None,
                               "cash": None, "cents": None, "verdict": "", "noted_at": ""}
        cash = _cash(obs, airline)
        if cash:
            row["cash"] = cash["price"]
            row["cash_stops"] = cash["stops"]
        try:
            noted = json.loads(store.meta(_key(watch, airline)) or "null")
        except ValueError:
            noted = None
        if noted and noted.get("miles"):
            row.update(miles_each=noted["miles"], taxes_each=noted.get("taxes", 0.0), noted_at=noted.get("at", ""),
                       miles=noted["miles"] * seats, taxes=round(noted.get("taxes", 0.0) * seats, 2))
            if row["cash"]:
                cents = (row["cash"] - row["taxes"]) / row["miles"] * 100
                row["cents"] = round(cents, 2)
                row["verdict"] = verdict(cents)
        out.append(row)
    return out


def lines(watch: fares.Watch, travellers: Travellers, store: fares.FareStore) -> List[str]:
    """Plain text for the CLI and Sam."""
    out = []
    for r in options(watch, travellers, store):
        if r["miles"] is None:
            cash = f" (cash {fares._money(r['cash'])} for all {r['seats']})" if r["cash"] else ""
            out.append(f"{r['airline']} miles: not noted yet{cash}.")
            continue
        head = f"{r['airline']}: {r['miles']:,} miles + ${r['taxes']:,.2f} for all {r['seats']} ({r['miles_each']:,} each)"
        if r["cents"] is None:
            out.append(head + "; no cash price for this airline yet to compare.")
            continue
        advice = {"miles": "a good use of miles", "cash": "pay cash and keep the miles",
                  "either": "a fair use of miles; cash is fine too"}[r["verdict"]]
        out.append(f"{head} vs {fares._money(r['cash'])} cash: {r['cents']:.1f}¢ a mile, {advice}.")
    return out
