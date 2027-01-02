# ruff: noqa: E501
"""Sam's answers about school breaks, trip ideas and flight prices.

No model and no network: breaks come from the school calendar, ideas from
your wishlist, prices from the checks already stored on this Mac.

  "When is the next school break?"          "When is spring break?"
  "Any long weekends coming up?"            "How long is summer break?"
  "Any flight deals for spring break?"      "How much are flights to Puerto Rico?"
  "When should I book for Thanksgiving?"    "Plan something for Memorial Day"
  "What's on my travel wishlist?"
"""

from __future__ import annotations

import re
from datetime import date, timedelta
from typing import Any, List, Optional

from shield.planning import breaks as breaks_mod
from shield.planning import fares, prefs

_BREAK = re.compile(r"\b(?:breaks?|long weekends?|vacations?|getaways?|recess|school holidays?|days? off (?:from )?school|no school days|time off school)\b", re.I)
_FLIGHT = re.compile(r"\b(?:flights?|fares?|airfare|plane tickets?|tickets?|deals?)\b", re.I)
_BOOK = re.compile(r"\b(?:when should (?:i|we) book|best time to book|(?:a )?good time to book|time to book|ready to book|book (?:the )?(?:flights?|tickets?)|should (?:i|we) book)\b", re.I)
# "Anything ready to book?", "Is it time to book?" with no break named: every trip that's ready.
_READY_ANY = re.compile(r"\b(?:anything|any trips?|anything on my wishlist)\b.*\b(?:ready|time) to book\b|^\s*(?:sam,?\s*)?(?:is it|is now a good) time to book\b|\bready to book\b", re.I)
_IDEAS = re.compile(r"\b(?:plan(?:s|ned|ning)?|ideas?|options?|what (?:should|can|could|will) we do|where\b.*\b(?:go|going|travel|plans?|visit|trip)|suggest(?:ions?)?|trips?|destinations?)\b", re.I)
_WISHLIST = re.compile(r"\b(?:wish ?list|places? (?:i|we) want to (?:go|visit)|bucket list)\b", re.I)
_LIST_ALL = re.compile(r"\b(?:all|list|every|upcoming|coming up|this year|rest of the year|school year)\b", re.I)
_HOW_LONG = re.compile(r"\bhow (?:long|many days)\b", re.I)
_PRICE = re.compile(r"\b(?:how much|price|prices|cost|costs|cheap|cheapest)\b", re.I)
# Questions about a single school day are the about-me answers' ("is there school on Monday?").
_ONE_DAY = re.compile(r"\bschool (?:on|tomorrow|today)\b|\bbus\b|\breopen|\bback to school\b|\bschool (?:start|resume)s? again\b", re.I)
# Commands ("add school holiday party on the 23rd") go to the agent, which proposes them.
_COMMAND = re.compile(r"^\s*(?:please\s+)?(?:add|schedule|create|put|remind|set|move|cancel|delete|remove|email|send|text)\b", re.I)

# Booked trips: "when is our flight?", "what's our confirmation number?", "when do we leave for the airport?"
_TRIP = re.compile(r"\b(?:our|my) (?:flights?|trip|itinerary|booking|reservation)\b|\bconfirmation (?:code|number|#)\b|\brecord locator\b"
                   r"|\bleave for the airport\b|\b(?:when|what time) (?:do|are|should) (?:we|i) (?:fly|flying|leave|leaving|land|landing)\b"
                   r"|\bcheck[- ]?in\b.*\bflights?\b|\bflights?\b.*\bcheck[- ]?in\b|\bitinerary\b", re.I)

# "Check my email for the flight I booked", "I booked Las Vegas", "read my emails and update my plans"
_SCAN = re.compile(r"\b(?:check|read|look (?:at|through)|scan|search|go through)\b.*\b(?:e-?mails?|inbox|mail)\b.*"
                   r"\b(?:book(?:ing|ings|ed)?|flights?|trips?|itinerar(?:y|ies)|confirmations?|plans?)\b"
                   r"|\b(?:i|we) (?:just |have )?booked\b|\bupdate (?:my |our |the )?plans?(?: page)?\b", re.I)

_NOT_FLIGHT = re.compile(r"\b(?:hotel|airbnb|car rental|rental car|restaurant|appointment|doctor|dentist|order|package|delivery|amazon|uscis|case)\b", re.I)

KINDS = [
    ("thanksgiving", re.compile(r"\bthanksgiving\b", re.I)),
    ("winter", re.compile(r"\b(?:christmas|winter|holiday) (?:break|vacation|holidays?)\b|\bchristmas\b|\bwinter break\b|\bnew year'?s?\b", re.I)),
    ("february", re.compile(r"\b(?:february|mid-?winter|presidents'? ?day)\b", re.I)),
    ("spring", re.compile(r"\b(?:spring|easter)\b", re.I)),
    ("summer", re.compile(r"\bsummer\b", re.I)),
    ("long weekend", re.compile(r"\blong weekends?\b", re.I)),
]
NAMED = re.compile(r"\b(memorial day|labor day|mlk|martin luther king|columbus day|indigenous peoples'? day|veterans'? day|juneteenth|independence day|presidents'? day|good friday|rosh hashanah|yom kippur|diwali|lunar new year|eid)\b", re.I)


def _kind(q: str) -> str:
    return next((k for k, rx in KINDS if rx.search(q)), "")


def _d(day: date) -> str:
    return f"{day.strftime('%a %b')} {day.day}"


def _span(b: breaks_mod.Break) -> str:
    end = f"{_d(b.end)} (estimated)" if b.estimated else _d(b.end)
    return f"{_d(b.start)} to {end}, {b.days} days"


def _away(start: date, today: date) -> str:
    days = (start - today).days
    if days <= 0:
        return "now"
    if days == 1:
        return "tomorrow"
    if days < 14:
        return f"in {days} days"
    return f"in {days // 7} weeks"


def _matches(b: breaks_mod.Break, kind: str, named: str) -> bool:
    if named:
        word = named.casefold().replace("mlk", "martin luther king")
        return word.split("'")[0] in b.name.casefold()
    if kind == "long weekend":
        return b.days <= 4
    return not kind or b.kind == kind


def _thanksgiving(year: int) -> date:
    first = date(year, 11, 1)
    return first + timedelta(days=(3 - first.weekday()) % 7 + 21)


def _estimated(kind: str, today: date) -> Optional[breaks_mod.Break]:
    """Thanksgiving and Christmas when the school's calendar for that year isn't out yet."""
    for year in (today.year, today.year + 1):
        if kind == "thanksgiving":
            thu = _thanksgiving(year)
            b = breaks_mod.Break(thu - timedelta(days=1), thu + timedelta(days=3), "Thanksgiving", "thanksgiving", estimated=True)
        elif kind == "winter":
            start = date(year, 12, 24)
            b = breaks_mod.Break(start, date(year + 1, 1, 1), "Winter break", "winter", estimated=True)
        else:
            return None
        if b.start > today:
            return b
    return None


def _wishlist_lines(wishes: List[prefs.Wish]) -> List[str]:
    if not wishes:
        return ['Your travel wishlist is empty. Add a place on the Mac: shield plan wish add "Orlando" --airport MCO --days 4-7 --season spring.']
    out = [f"Your travel wishlist has {len(wishes)} place{'s' * (len(wishes) != 1)}:"]
    for w in wishes:
        how = f"fly to {'/'.join(w.airports)}" if w.flies else "a drive"
        length = f"{w.min_days}" if w.min_days == w.max_days else f"{w.min_days} to {w.max_days}"
        out.append(f"- {w.place}: {length} days, {how}, for {', '.join(w.seasons) or 'any break'}.")
    return out


def _idea_lines(b: breaks_mod.Break, wishes: List[prefs.Wish], origins: List[str], store: fares.FareStore,
                today: date, prices_only: bool = False, place: str = "") -> List[str]:
    out = []
    fitting = [w for w in wishes if w.suits(b.kind, b.days) and (not place or w.place.casefold() == place)]
    watch_by = {w.wish.place: w for w in fares.watches([b], fitting, origins)}
    for wish in fitting:
        if prices_only and not wish.flies:
            continue
        depart, ret = fares.trip_dates(b, wish)
        days = (ret - depart).days + 1
        how = f"fly to {'/'.join(wish.airports)}" if wish.flies else "drive"
        line = f"{wish.place}: {days} days, {fares._on(depart)} to {fares._on(ret)}, {how}."
        watch = watch_by.get(wish.place)
        if watch is not None:
            advice = fares.advise(watch, store.history(watch.id), today)
            line += f" {advice.headline}"
            if advice.latest is not None:
                line += "".join(f" {d}." for d in fares.fare_lines(advice.latest))
                if advice.latest.typical_low and advice.latest.typical_high:
                    line += f" Typical for those dates: ${advice.latest.typical_low:,} to ${advice.latest.typical_high:,}."
            line += f" {fares.book_when(watch, today)}"
        elif wish.flies and not origins:
            line += " Add your home airport on the Mac to watch prices: shield plan airports EWR."
        out.append(line)
    return out


def _cards(b: breaks_mod.Break, wishes: List[prefs.Wish], origins: List[str], store: Any, fare_store: fares.FareStore,
           today: date, place: str = "") -> List[Any]:
    from shield.planning import ready as ready_mod

    fitting = [w for w in wishes if w.suits(b.kind, b.days) and (not place or w.place.casefold() == place)]
    travellers = prefs.travellers(store, today)
    out = []
    for watch in fares.watches([b], fitting, origins):
        card = ready_mod.ready(watch, fares.advise(watch, fare_store.history(watch.id), today), fare_store, travellers, today)
        if card is not None:
            out.append(card)
    return out


def _card_lines(card: Any) -> List[str]:
    lines = [f"Yes, book {card.place} for {card.brk_name}: {card.summary()} {card.why} Book by {fares._on(card.book_by)}."]
    lines += [f"Also: {o}." for o in card.others[:2]]
    lines.append("Open Plans in the app for the links and a short checklist. SHIELD doesn't book: you do, on the airline or Google Flights.")
    return lines


def _scan_answer(q: str, today: date, trip_store: Any = None, scan: Any = None) -> str:
    """Read airline confirmations in Apple Mail now (the last 60 days, on the Mac, no model), tie them
    to your plans, and say what's booked."""
    from shield.planning import trips as trips_mod

    store = trip_store or trips_mod.TripStore()
    try:
        found = (scan or trips_mod.scan)(store, days=60, today=today)
    except Exception as exc:  # noqa: BLE001 - Mail not readable, etc.
        return f"I couldn't read your mail just now ({type(exc).__name__}). On the Mac: shield trip scan."
    if not found:
        if [t for t in trips_mod.upcoming(store, today) if t.segments]:
            return "No new airline emails since I last looked. " + (_trip_answer(q, today, store) or "")
        return ("I didn't find an airline confirmation in your mail from the last 60 days. If the booking email "
                "came from a travel site I don't know, add the flights on the Mac with shield trip add.")
    found = [(how, store.get(t.id) or t) for how, t in found]  # as linked to your plans
    names = []
    for _, t in found:
        where = t.place or trips_mod.city(trips_mod.destination(t))
        if where not in names:
            names.append(where)
    head = f"Found your booking{'s' if len(names) > 1 else ''} for {', '.join(names)} and updated Plans"
    head += ": no more price checks for that trip." if any(t.brk_key for _, t in found) else "."
    return head + "\n" + (_trip_answer(q, today, store) or "")


def _trip_answer(q: str, today: date, trip_store: Any = None) -> Optional[str]:
    from shield.planning import trips as trips_mod

    store = trip_store or trips_mod.TripStore()
    upcoming = [t for t in trips_mod.upcoming(store, today) if t.segments]
    if not upcoming:
        return ("I don't see a booked trip yet. SHIELD reads airline confirmation emails every few hours; "
                "to read them now, run shield trip scan on the Mac.")
    kind = _kind(q)
    pick = next((t for t in upcoming if t.place and re.search(rf"\b{re.escape(t.place)}\b", q, re.I)), None)
    if pick is None and kind:
        pick = next((t for t in upcoming if t.brk_key.startswith(kind + ":")), None)
    t = pick or upcoming[0]
    home, drive = trips_mod._home_airports(), store.drive_minutes()
    where = t.place or trips_mod.city(trips_mod.destination(t))
    head = f"Your {'next ' if pick is None and len(upcoming) > 1 else ''}trip to {where}: {t.airline}"
    head += f", confirmation {' '.join(t.code)}." if t.code else "."  # spelled out, so it's clear when spoken
    if t.status != "booked":
        head += " The airline sent a cancellation email for it: check the booking."
    out = [head]
    for leg in t.legs():
        for s in leg:
            lands = f", lands {trips_mod._clock_text(s.arrive)}" if s.arrive else ""
            out.append(f"{trips_mod._when(s.depart)}: {s.number} {s.origin} to {s.dest}{lands}.")
    said = set()
    for r in trips_mod.reminders(t, home, drive):
        if r.kind in ("checkin", "leave") and r.kind not in said and r.at.date() >= today:  # the next of each
            said.add(r.kind)
            out.append(r.text if r.kind == "leave" else f"Check-in opens {trips_mod._when(r.at)}.")
    return "\n".join(out)


def answer(question: str, today: Optional[date] = None, *, store: Any = None, about_text: Optional[str] = None,
           fare_store: Optional[fares.FareStore] = None, events: Optional[List[Any]] = None,
           trip_store: Any = None, act: bool = True) -> Optional[str]:
    """act=False: only say whether this is a plans question (the router), without reading mail."""
    q = (question or "").strip()
    if not q or len(q) > 250 or _ONE_DAY.search(q) or _COMMAND.search(q):
        return None
    if _SCAN.search(q) and not _NOT_FLIGHT.search(q):
        return _scan_answer(q, today or date.today(), trip_store) if act else "scan"
    if _TRIP.search(q) and not _NOT_FLIGHT.search(q):
        return _trip_answer(q, today or date.today(), trip_store)
    wishlist, flight, book = bool(_WISHLIST.search(q)), bool(_FLIGHT.search(q)), bool(_BOOK.search(q))
    kind, named = _kind(q), (NAMED.search(q).group(1) if NAMED.search(q) else "")
    wishes = prefs.wishes(about_text)
    place = next((w.place.casefold() for w in wishes if re.search(rf"\b{re.escape(w.place)}\b", q, re.I)), "")
    about_breaks = bool(_BREAK.search(q)) or ((kind or named) and (flight or book or _IDEAS.search(q) or _HOW_LONG.search(q)
                                                                   or re.search(r"\bwhen\b", q, re.I)))
    ready_any = bool(_READY_ANY.search(q)) and not (kind or named or place)
    if not (wishlist or about_breaks or ready_any or (flight and (place or kind or named)) or (book and (kind or named or place))):
        return None
    if wishlist and not about_breaks:
        return "\n".join(_wishlist_lines(wishes))

    if store is None:
        from shield.ontology.store import get_store

        store = get_store()
    fare_store = fare_store or fares.FareStore()
    if not breaks_mod.school_children(store) and not any(w.dated for w in wishes):
        return ("I don't know the school calendar yet. On the Mac, add the school's calendar to about-me "
                '(calendar = "<its name in the Calendar app>" on the school).')
    today = today or date.today()
    found = breaks_mod.find(store, today, events=events, wishlist=wishes)
    origins = prefs.home_airports(store)
    if ready_any:
        cards = [c for b in found for c in _cards(b, wishes, origins, store, fare_store, today)]
        if not cards:
            from shield.planning import ready as ready_mod

            fitting = [(b, w) for b in found for w in fares.watches([b], [x for x in wishes if x.suits(b.kind, b.days)], origins)]
            due = [ready_mod.waiting(w, fares.advise(w, fare_store.history(w.id), today), fare_store, today)
                   for _, w in fitting if fare_store.history(w.id)]
            return "\n".join(["Nothing is ready to book yet."] + due[:3]) if due else (
                "Nothing is ready to book yet. SHIELD tells you when a trip on your wishlist hits a good price "
                "or its booking window is closing.")
        return "\n".join(line for c in cards for line in _card_lines(c))
    chosen = [b for b in found if _matches(b, kind, named)]
    if place and not (kind or named):  # "flights to Orlando": the next break Orlando suits
        wish = next(w for w in wishes if w.place.casefold() == place)
        chosen = [b for b in chosen if wish.suits(b.kind, b.days)] or chosen
    if not chosen and kind in ("thanksgiving", "winter"):
        guess = _estimated(kind, today)
        chosen = [guess] if guess else []
    if not chosen:
        what = named or kind or "school break"
        return f"I don't see {what} on the school calendar in the next 13 months."

    if flight or book or place:
        b = chosen[0]
        rule = fares.rule_for(b.kind)
        lines = [f"{b.name} is {_span(b)}, {_away(b.start, today)}."]
        if book:
            from shield.planning import ready as ready_mod

            done = ready_mod.booked_place(fare_store, b.key)
            if done:
                return f"You've booked {done} for {b.name} ({_span(b)}), so SHIELD has stopped checking prices for it."
            cards = _cards(b, wishes, origins, store, fare_store, today, place)
            if cards:
                return "\n".join(lines + [line for c in cards for line in _card_lines(c)])
            from shield.planning import ready as ready_mod

            why = [ready_mod.waiting(w, fares.advise(w, fare_store.history(w.id), today), fare_store, today)
                   for w in fares.watches([b], [x for x in wishes if x.suits(b.kind, b.days) and (not place or x.place.casefold() == place)], origins)
                   if fare_store.history(w.id)]
            lines.append("Not yet." + (" " + " ".join(why) if why else " Nothing for this break is at a good price or near its booking deadline."))
        ideas = _idea_lines(b, wishes, origins, fare_store, today, prices_only=True, place=place)
        lines += ideas
        if not ideas:
            lines.append("No wishlist place with an airport suits this break, so there are no prices to watch. Add one on the Mac with shield plan wish add.")
        opens, closes = b.start - timedelta(days=rule["book_from"]), b.start - timedelta(days=rule["book_by"])
        if book or not ideas:
            if closes >= today:
                lines.append(f"Best time to book, by SHIELD's rule of thumb for {b.kind}: {fares._on(opens)} to {fares._on(closes)}.")
            else:
                lines.append(f"The usual booking window closed on {fares._on(closes)}: book soon.")
        if b.estimated and b.kind in ("thanksgiving", "winter"):
            lines.append("Those dates are estimated: next year's school calendar isn't out yet.")
        if ideas and not fares.get_key():
            lines.append("Price checks are off: add a flight-price key on the Mac with shield plan key.")
        return "\n".join(lines)

    if (_IDEAS.search(q) or wishlist) and not _HOW_LONG.search(q):
        b = chosen[0]
        lines = [f"{b.name} is {_span(b)}, {_away(b.start, today)}."]
        ideas = _idea_lines(b, wishes, origins, fare_store, today)
        lines += ["Ideas from your wishlist:", *[f"- {i}" for i in ideas]] if ideas else [
            "Nothing on your wishlist suits it yet. Add a place on the Mac: shield plan wish add \"<place>\" --days 3-4 --season \"long weekend\"."]
        return "\n".join(lines)

    if (_LIST_ALL.search(q) and not kind and not named) or kind == "long weekend":
        shown = chosen[:6]
        noun = "long weekends" if kind == "long weekend" else "school breaks of 3 days or more"
        lines = [f"Upcoming {noun}:"] + [f"- {b.name}: {_span(b)}, {_away(b.start, today)}." for b in shown]
        return "\n".join(lines)
    b = chosen[0]
    head = "The next school break is " if not (kind or named) else ""
    text = f"{head}{b.name}: {_span(b)}, {_away(b.start, today)}."
    if not (kind or named) and len(chosen) > 1:
        nxt = chosen[1]
        text += f" After that, {nxt.name}: {_d(nxt.start)} to {_d(nxt.end)}."
    return text


