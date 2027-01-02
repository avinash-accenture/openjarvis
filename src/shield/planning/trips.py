# ruff: noqa: E501
"""Trips you've booked, read from airline confirmation emails.

SHIELD looks at mail from airlines (and a few booking sites) whose subject
says confirmation, itinerary, receipt or similar, and reads only the flight
facts: confirmation code, flight numbers, airports, dates and times. It
reads the schema.org FlightReservation data many airlines embed first, then
the plain text. No model sees the email: its content is untrusted data, and
nothing in it is followed as an instruction. The email itself isn't copied;
only those facts are kept, in trips.db on this Mac.

From a trip SHIELD works out reminders (online check-in 24 hours before
each leg, when to leave for the airport), shows the forecast at the
destination as the trip gets close, and can prepare calendar entries for
each flight, which wait for your approval like any other write.
"""

from __future__ import annotations

import hashlib
import json
import logging
import os
import re
import sqlite3
import threading
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple

from shield.planning import fares

logger = logging.getLogger(__name__)

AIRLINES = {
    "B6": "JetBlue", "UA": "United", "AA": "American", "DL": "Delta", "AS": "Alaska", "WN": "Southwest",
    "NK": "Spirit", "F9": "Frontier", "HA": "Hawaiian", "SY": "Sun Country", "G4": "Allegiant", "MX": "Breeze",
    "AC": "Air Canada", "AM": "Aeromexico", "CM": "Copa", "BA": "British Airways", "VS": "Virgin Atlantic",
    "LH": "Lufthansa", "AF": "Air France", "KL": "KLM", "EK": "Emirates", "QR": "Qatar Airways", "AI": "Air India",
    "TP": "TAP Air Portugal", "EI": "Aer Lingus", "IB": "Iberia", "WS": "WestJet",
}
# Where confirmations come from (the sender's address contains one of these).
SENDERS = {
    "jetblue.com": "JetBlue", "united.com": "United", "aa.com": "American", "delta.com": "Delta",
    "alaskaair.com": "Alaska", "southwest.com": "Southwest", "spirit.com": "Spirit", "flyfrontier.com": "Frontier",
    "hawaiianairlines.com": "Hawaiian", "suncountry.com": "Sun Country", "allegiantair.com": "Allegiant",
    "flybreeze.com": "Breeze", "aircanada.com": "Air Canada", "aeromexico.com": "Aeromexico", "copaair.com": "Copa",
    "britishairways.com": "British Airways", "lufthansa.com": "Lufthansa", "airfrance.com": "Air France",
    "emirates.com": "Emirates", "airindia.com": "Air India", "westjet.com": "WestJet",
    "expedia.com": "", "kayak.com": "", "priceline.com": "", "orbitz.com": "", "hopper.com": "",
}
_SUBJECT = re.compile(r"\b(?:confirm(?:ation|ed)?|itinerary|receipt|reservation|booking|e-?ticket|trip (?:to|details|summary)|your (?:flight|trip)|schedule change|cancel(?:l?ation|l?ed))\b", re.I)
_PROMO = re.compile(r"(?:\bsale\b|\bdeals?\b|% off|\bmiles?\b.*\b(?:earn|bonus)|\bsurvey\b|\bnewsletter\b|\boffer\b|\bsweepstakes\b|\bcard\b.*\bapproved\b)", re.I)
_CANCEL = re.compile(r"\bcancel(?:l?ation|l?ed)\b", re.I)
_CODE = re.compile(r"(?:confirmation(?:\s+(?:code|number|#))?|record locator|booking (?:reference|code|number)|reservation (?:code|number)|trip locator|PNR)\s*(?:is|:|#)?\s*:?\s*\b([A-Z0-9]{6})\b", re.I)
_FLIGHT_NO = re.compile(r"\b(" + "|".join(sorted(AIRLINES, key=len, reverse=True)) + r")\s?(\d{1,4})\b")
_FLIGHT_WORD = re.compile(r"\bflight\s*(?:#|number|no\.?)?\s*(\d{1,4})\b", re.I)
_ROUTE = re.compile(r"\b([A-Z]{3})\b\s*(?:→|->|–|—|-|to)\s*\b([A-Z]{3})\b")
_PAREN = re.compile(r"\(([A-Z]{3})\)")
_TIME = re.compile(r"\b(\d{1,2}):(\d{2})\s*([AaPp]\.?[Mm]\.?)?(?!\d)")
_MONTHS = {m: i + 1 for i, m in enumerate(["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"])}
_DATE_TEXT = re.compile(r"\b(?:(?:mon|tue|wed|thu|fri|sat|sun)[a-z]*,?\s+)?(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?\s+(\d{1,2})(?:st|nd|rd|th)?(?:,?\s+(\d{4}))?\b", re.I)
_DATE_DMY = re.compile(r"\b(\d{1,2})\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec)[a-z]*\.?,?\s+(\d{4})\b", re.I)
_DATE_NUM = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b|\b(\d{1,2})/(\d{1,2})/(\d{4})\b")
NOT_AIRPORTS = {"THE", "AND", "FOR", "YOU", "USD", "TSA", "PNR", "FAQ", "APP", "NOW", "NEW", "OUR", "ALL", "ANY", "GET",
                "MON", "TUE", "WED", "THU", "FRI", "JAN", "FEB", "MAR", "APR", "MAY", "JUN", "JUL", "AUG", "SEP", "OCT",
                "NOV", "DEC", "EST", "EDT", "PST", "PDT", "CST", "CDT", "MST", "MDT", "AST", "UTC", "GMT", "VIP", "TBD"}
CHECKIN_HOURS = 24
AIRPORT_EARLY = {False: 120, True: 180}  # minutes before departure: domestic, international
DEFAULT_DRIVE = 45


@dataclass
class Segment:
    airline: str
    number: str        # "B6 1203"
    origin: str
    dest: str
    depart: datetime   # local time at the origin
    arrive: Optional[datetime] = None

    def key(self) -> str:
        return f"{self.number}:{self.depart.isoformat(timespec='minutes')}"


@dataclass
class Trip:
    id: str
    code: str
    airline: str
    segments: List[Segment]
    source: str = "mail"       # mail | manual
    message_id: str = ""
    received: str = ""
    status: str = "booked"     # booked | cancelled?
    place: str = ""
    brk_key: str = ""
    note: str = ""             # e.g. the flights couldn't be read

    @property
    def start(self) -> Optional[datetime]:
        return min((s.depart for s in self.segments), default=None)

    @property
    def end(self) -> Optional[datetime]:
        return max(((s.arrive or s.depart) for s in self.segments), default=None)

    def legs(self) -> List[List[Segment]]:
        """Flights grouped into journeys: a new leg after a stop of 12 hours or more."""
        out: List[List[Segment]] = []
        for s in sorted(self.segments, key=lambda s: s.depart):
            prev = out[-1][-1] if out else None
            if prev is None or s.depart - (prev.arrive or prev.depart) >= timedelta(hours=12):
                out.append([s])
            else:
                out[-1].append(s)
        return out


# ---------------------------------------------------------------------------
# Reading a confirmation (no model: structured data, then text)
# ---------------------------------------------------------------------------


def _airline_from(sender: str) -> str:
    s = sender.casefold()
    return next((name for dom, name in SENDERS.items() if dom in s), "")


def from_sender(sender: str) -> bool:
    s = sender.casefold()
    return any(dom in s for dom in SENDERS)


def looks_like_confirmation(subject: str) -> bool:
    return bool(_SUBJECT.search(subject or "")) and not _PROMO.search(subject or "")


def _dt(value: Any) -> Optional[datetime]:
    """An ISO time from structured data, as local time at that airport (offset dropped)."""
    try:
        d = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None
    return d.replace(tzinfo=None)


def _walk(node: Any) -> Iterable[Dict[str, Any]]:
    if isinstance(node, dict):
        yield node
        for v in node.values():
            yield from _walk(v)
    elif isinstance(node, list):
        for v in node:
            yield from _walk(v)


def _code_of(airport: Any) -> str:
    if isinstance(airport, dict):
        return str(airport.get("iataCode") or "").upper()[:3]
    return str(airport or "").upper()[:3] if re.fullmatch(r"[A-Za-z]{3}", str(airport or "")) else ""


def from_structured(html: str) -> Tuple[str, List[Segment]]:
    """(code, segments) from schema.org FlightReservation blocks in the HTML."""
    code, segs = "", []
    for block in re.findall(r"<script[^>]+application/ld\+json[^>]*>(.*?)</script>", html or "", re.I | re.S):
        try:
            data = json.loads(block.strip())
        except ValueError:
            continue
        for node in _walk(data):
            if str(node.get("@type", "")).endswith("FlightReservation"):
                code = code or str(node.get("reservationNumber") or "").strip().upper()[:12]
                flight = node.get("reservationFor") or {}
                if not isinstance(flight, dict):
                    continue
                airline = flight.get("airline") or {}
                iata = str(airline.get("iataCode") or "").upper() if isinstance(airline, dict) else ""
                name = (str(airline.get("name") or "") if isinstance(airline, dict) else "") or AIRLINES.get(iata, iata)
                number = re.sub(r"\D", "", str(flight.get("flightNumber") or ""))
                origin, dest = _code_of(flight.get("departureAirport")), _code_of(flight.get("arrivalAirport"))
                depart = _dt(flight.get("departureTime"))
                if number and origin and dest and depart:
                    segs.append(Segment(name, f"{iata} {number}".strip(), origin, dest, depart, _dt(flight.get("arrivalTime"))))
    return code, _dedupe(segs)


def _dedupe(segs: List[Segment]) -> List[Segment]:
    seen, out = set(), []
    for s in sorted(segs, key=lambda s: s.depart):
        if s.key() not in seen:
            seen.add(s.key())
            out.append(s)
    return out


def _dates(text: str, received: date) -> List[Tuple[int, date]]:
    """(position, date) for every date in the text; a date without a year is the next one after the email."""
    out = []
    for m in _DATE_TEXT.finditer(text):
        month, day = _MONTHS[m.group(1).lower()[:3]], int(m.group(2))
        year = int(m.group(3)) if m.group(3) else received.year
        try:
            d = date(year, month, day)
        except ValueError:
            continue
        if not m.group(3) and d < received - timedelta(days=2):
            d = d.replace(year=d.year + 1)
        out.append((m.start(), d))
    for m in _DATE_DMY.finditer(text):
        try:
            out.append((m.start(), date(int(m.group(3)), _MONTHS[m.group(2).lower()[:3]], int(m.group(1)))))
        except ValueError:
            continue
    for m in _DATE_NUM.finditer(text):
        try:
            d = date(int(m.group(1)), int(m.group(2)), int(m.group(3))) if m.group(1) else date(int(m.group(6)), int(m.group(4)), int(m.group(5)))
        except ValueError:
            continue
        out.append((m.start(), d))
    return sorted(out)


def _clock(m: re.Match) -> Optional[Tuple[int, int]]:
    h, mi, ampm = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower().replace(".", "")
    if mi > 59 or h > 23 or (ampm and not 1 <= h <= 12):
        return None
    if ampm == "pm" and h != 12:
        h += 12
    elif ampm == "am" and h == 12:
        h = 0
    return h, mi


def from_text(text: str, received: date, sender_airline: str = "") -> Tuple[str, List[Segment]]:
    """(code, segments) from the email's text: each flight number with the
    route, date and times written near it."""
    text = text or ""
    code = ""
    for m in _CODE.finditer(text):
        if re.search(r"[A-Z]", m.group(1).upper()) and m.group(1).upper() not in NOT_AIRPORTS:
            code = m.group(1).upper()
            break
    dates = _dates(text, received)
    found = [(m.start(), m.end(), m.group(1), m.group(2)) for m in _FLIGHT_NO.finditer(text)]
    if not found and sender_airline:
        iata = next((k for k, v in AIRLINES.items() if v == sender_airline), "")
        found = [(m.start(), m.end(), iata, m.group(1)) for m in _FLIGHT_WORD.finditer(text)]
    segs = []
    for i, (start, end, iata, num) in enumerate(found):
        stop = found[i + 1][0] if i + 1 < len(found) else len(text)
        after = text[end:min(stop, end + 400)]
        before = text[max(0, start - 200):start]
        route = _ROUTE.search(after) or _ROUTE.search(before)
        pair: Tuple[str, str] = (route.group(1), route.group(2)) if route else ("", "")
        if not route:
            codes = [c for c in _PAREN.findall(after) if c not in NOT_AIRPORTS]
            if len(codes) >= 2:
                pair = (codes[0], codes[1])
        if not all(pair) or any(c in NOT_AIRPORTS for c in pair):
            continue
        times = [t for t in (_clock(m) for m in _TIME.finditer(after)) if t]
        # The date written right after the flight number, else the nearest one before it.
        prior = next(((pos, d) for pos, d in reversed(dates) if pos <= start), None)
        later = next(((pos, d) for pos, d in dates if end <= pos < min(stop, end + 400)), None)
        if later and "\n" not in text[end:later[0]]:  # on the flight's own line
            day = later[1]
        elif prior and start - prior[0] <= 300:
            day = prior[1]
        else:
            day = (later or prior or (0, None))[1]
        if day is None or not times:
            continue
        depart = datetime.combine(day, datetime.min.time()).replace(hour=times[0][0], minute=times[0][1])
        arrive = None
        if len(times) > 1:
            arrive = depart.replace(hour=times[1][0], minute=times[1][1])
            if arrive < depart:
                arrive += timedelta(days=1)  # lands after midnight
        name = AIRLINES.get(iata, sender_airline or iata)
        segs.append(Segment(name, f"{iata} {num}".strip(), pair[0], pair[1], depart, arrive))
    return code, _dedupe(segs)


def read_confirmation(subject: str, sender: str, text: str, html: str, received: date, message_id: str = "",
                      received_at: str = "") -> Optional[Trip]:
    """A trip from one email, or None if it isn't a flight confirmation SHIELD can use."""
    if not looks_like_confirmation(subject):
        return None
    airline = _airline_from(sender)
    code, segs = from_structured(html)
    if not segs:
        code2, segs = from_text(text, received, airline)
        code = code or code2
    if not code and not segs:
        return None
    airline = airline or (segs[0].airline if segs else "")
    status = "cancelled?" if _CANCEL.search(subject) else "booked"
    note = "" if segs else "SHIELD found the confirmation but couldn't read the flights in it: add them with shield trip add."
    tid = f"{airline or 'trip'}:{code}" if code else "trip:" + hashlib.sha1("|".join(s.key() for s in segs).encode()).hexdigest()[:10]
    return Trip(tid.casefold(), code, airline, segs, "mail", message_id, received_at or received.isoformat(), status, note=note)


# ---------------------------------------------------------------------------
# The store
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS trips (
  id TEXT PRIMARY KEY, code TEXT, airline TEXT, source TEXT, message_id TEXT, received TEXT,
  status TEXT, place TEXT, brk_key TEXT, note TEXT, hidden INTEGER DEFAULT 0, segments TEXT
);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""
_lock = threading.Lock()


def _seg_json(segs: List[Segment]) -> str:
    return json.dumps([{"airline": s.airline, "number": s.number, "origin": s.origin, "dest": s.dest,
                        "depart": s.depart.isoformat(), "arrive": s.arrive.isoformat() if s.arrive else ""} for s in segs])


def _segs(text: str) -> List[Segment]:
    out = []
    for d in json.loads(text or "[]"):
        out.append(Segment(d["airline"], d["number"], d["origin"], d["dest"], datetime.fromisoformat(d["depart"]),
                           datetime.fromisoformat(d["arrive"]) if d.get("arrive") else None))
    return out


class TripStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or fares.folder() / "trips.db"
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        os.chmod(self.path, 0o600)

    def save(self, trip: Trip) -> str:
        """Add or update (a newer email for the same confirmation replaces the flights). 'added' | 'updated' | 'same' | 'hidden'."""
        with _lock, self._conn:
            row = self._conn.execute("SELECT * FROM trips WHERE id = ?", (trip.id,)).fetchone()
            if row is not None and row["hidden"]:
                return "hidden"
            if row is not None:
                if row["received"] and trip.received and trip.received < row["received"]:
                    return "same"  # an older email
                if not trip.segments:  # e.g. a cancellation with no flights: keep the flights we have
                    trip.segments = _segs(row["segments"])
                if trip.status == "booked" and row["status"] != "booked" and not trip.segments:
                    trip.status = row["status"]
                trip.place, trip.brk_key = trip.place or row["place"], trip.brk_key or row["brk_key"]
                if _seg_json(trip.segments) == row["segments"] and trip.status == row["status"]:
                    return "same"
            self._conn.execute(
                "INSERT OR REPLACE INTO trips (id, code, airline, source, message_id, received, status, place, brk_key, note, hidden, segments)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,0,?)",
                (trip.id, trip.code, trip.airline, trip.source, trip.message_id, trip.received, trip.status, trip.place,
                 trip.brk_key, trip.note, _seg_json(trip.segments)))
            return "updated" if row is not None else "added"

    def all(self, include_hidden: bool = False) -> List[Trip]:
        rows = self._conn.execute("SELECT * FROM trips" + ("" if include_hidden else " WHERE hidden = 0")).fetchall()
        trips = [Trip(r["id"], r["code"], r["airline"], _segs(r["segments"]), r["source"], r["message_id"], r["received"],
                      r["status"], r["place"], r["brk_key"], r["note"]) for r in rows]
        return sorted(trips, key=lambda t: t.start or datetime.max)

    def get(self, trip_id: str) -> Optional[Trip]:
        return next((t for t in self.all() if t.id == trip_id), None)

    def hide(self, trip_id: str) -> bool:
        """Remove from SHIELD (a re-scan won't bring it back)."""
        with _lock, self._conn:
            return self._conn.execute("UPDATE trips SET hidden = 1 WHERE id = ?", (trip_id,)).rowcount > 0

    def link(self, trip_id: str, place: str, brk_key: str) -> None:
        with _lock, self._conn:
            self._conn.execute("UPDATE trips SET place = ?, brk_key = ? WHERE id = ?", (place, brk_key, trip_id))

    def meta(self, key: str) -> str:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else ""

    def set_meta(self, key: str, value: str) -> None:
        with _lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    def drive_minutes(self) -> int:
        return int(self.meta("drive_minutes") or DEFAULT_DRIVE)


# ---------------------------------------------------------------------------
# Scanning mail
# ---------------------------------------------------------------------------

Searcher = Callable[[str, int], List[Any]]  # (sender domain, days back) -> MailRefs
Loader = Callable[[Any], Tuple[str, str]]   # ref -> (text, html)


def _search(domain: str, days: int) -> List[Any]:
    from shield.connectors.apple_mail_search import search_messages

    return search_messages("", sender=domain, days_back=days, limit=40)


def _load(ref: Any) -> Tuple[str, str]:
    from shield.connectors.apple_mail_search import get_message, message_html

    full = get_message(ref.message_id) or ref
    return (full.body or ""), message_html(full)


def scan(store: Optional[TripStore] = None, days: int = 120, today: Optional[date] = None,
         search: Optional[Searcher] = None, load: Optional[Loader] = None) -> List[Tuple[str, Trip]]:
    """Read airline confirmations from the last *days* days. [(added|updated, trip)]."""
    store = store or TripStore()
    today = today or date.today()
    search, load = search or _search, load or _load
    out = []
    seen = set()
    for domain in SENDERS:
        try:
            refs = search(domain, days)
        except Exception:  # noqa: BLE001 - mail not readable: nothing to add
            logger.debug("mail search failed for %s", domain, exc_info=True)
            continue
        for ref in sorted(refs, key=lambda r: r.received):
            if ref.message_id in seen or not looks_like_confirmation(ref.subject):
                continue
            seen.add(ref.message_id)
            try:
                text, html = load(ref)
            except Exception:  # noqa: BLE001
                continue
            trip = read_confirmation(ref.subject, ref.sender, text, html, ref.received.date(), ref.message_id,
                                     ref.received.isoformat(timespec="minutes"))
            if trip is None or (trip.end and trip.end.date() < today - timedelta(days=1)):
                continue  # not a flight, or already over
            result = store.save(trip)
            if result in ("added", "updated"):
                out.append((result, trip))
    _link_all(store, today)
    store.set_meta("scanned_at", datetime.now().isoformat(timespec="seconds"))
    return out


def _link_all(store: TripStore, today: date) -> None:
    """Tie each trip to the break and wishlist place it's for, and mark that break booked."""
    try:
        from shield.ontology.store import get_store
        from shield.planning import breaks, prefs

        about = get_store()
        found = breaks.find(about, today)
        wishes = prefs.wishes()
    except Exception:  # noqa: BLE001 - no school calendar: trips still work
        return
    link(store, found, wishes, fares.FareStore())


def link(store: TripStore, found: List[Any], wishes: List[Any], fare_store: fares.FareStore) -> None:
    """Tie each booked trip to its place and break, and mark every school break it overlaps booked
    (you're away then: no other trips are priced or suggested for it)."""
    for trip in store.all():
        if trip.status != "booked" or not trip.segments:
            continue
        start = trip.start.date()  # type: ignore[union-attr]
        end = max(seg.depart for seg in trip.segments).date()
        dests = {s.dest for s in trip.segments}
        wish = next((w for w in wishes if dests & set(w.airports)), None)
        place = wish.place if wish else ""
        overlap = [b for b in found if b.start - timedelta(days=3) <= end and start <= b.end]
        # a trip on your own dates for this place first, else the school break it's in
        brk = next((b for b in overlap if wish is not None and b.kind == getattr(wish, "trip_kind", None)), None)
        brk = brk or next((b for b in overlap if not b.is_trip and b.start - timedelta(days=3) <= start <= b.end), None)
        brk = brk or next((b for b in overlap if not b.is_trip), None)
        if (place, brk.key if brk else "") != (trip.place, trip.brk_key):
            store.link(trip.id, place, brk.key if brk else "")
        label = place or city(destination(trip))
        for b in overlap:
            if (b is brk or not b.is_trip) and not fare_store.meta(f"booked:{b.key}"):
                fare_store.set_meta(f"booked:{b.key}", label)  # stops price checks for that break


# ---------------------------------------------------------------------------
# What happens when: reminders, forecast, calendar
# ---------------------------------------------------------------------------


@dataclass
class Reminder:
    key: str
    at: datetime
    kind: str    # checkin | leave | weather
    text: str


def _home_airports() -> List[str]:
    try:
        from shield.ontology.store import get_store
        from shield.planning.prefs import home_airports

        return home_airports(get_store())
    except Exception:  # noqa: BLE001
        return []


def _abroad(trip: Trip, home: List[str]) -> bool:
    try:
        from shield.planning.prefs import wishes

        for w in wishes():
            if set(w.airports) & {s.dest for s in trip.segments}:
                return w.abroad
    except Exception:  # noqa: BLE001
        pass
    return False


def reminders(trip: Trip, home: List[str], drive: int = DEFAULT_DRIVE, abroad: bool = False) -> List[Reminder]:
    """Check-in for each leg, leaving for the airport for legs from home, and the forecast 3 days before."""
    out = []
    for leg in trip.legs():
        first = leg[0]
        from_home = first.origin in home
        # Times are local to each airport; for a leg from elsewhere, remind an hour later in case that airport is behind.
        checkin = first.depart - timedelta(hours=CHECKIN_HOURS) + (timedelta(0) if from_home or not home else timedelta(hours=1))
        out.append(Reminder(f"checkin:{trip.id}:{first.key()}", checkin, "checkin",
                            f"Online check-in opens for {first.number} {first.origin} → {leg[-1].dest} ({_when(first.depart)})."))
        if from_home:
            early = AIRPORT_EARLY[abroad]
            leave = first.depart - timedelta(minutes=early + drive)
            out.append(Reminder(f"leave:{trip.id}:{first.key()}", leave, "leave",
                                f"Leave for {first.origin} by {_clock_text(leave)}: {first.number} departs {_clock_text(first.depart)} "
                                f"({early // 60} hours early for a {'international' if abroad else 'domestic'} flight, plus a {drive}-minute drive)."))
    if trip.segments:
        first = min(trip.segments, key=lambda s: s.depart)
        out.append(Reminder(f"weather:{trip.id}", first.depart - timedelta(days=3), "weather", "Forecast for your trip."))
    return sorted(out, key=lambda r: r.at)


def _clock_text(d: datetime) -> str:
    return f"{(d.hour % 12) or 12}:{d.minute:02d} {'AM' if d.hour < 12 else 'PM'}"


def _when(d: datetime) -> str:
    return f"{d.strftime('%a')} {d.strftime('%b')} {d.day}, {_clock_text(d)}"


# Common destinations, so a booked break reads "Booked: Orlando" rather than "MCO" when the place isn't on the wishlist.
CITIES = {
    "ATL": "Atlanta", "AUS": "Austin", "BNA": "Nashville", "BOS": "Boston", "BWI": "Baltimore", "CHS": "Charleston",
    "CLT": "Charlotte", "CUN": "Cancun", "DCA": "Washington", "DEN": "Denver", "DFW": "Dallas", "DTW": "Detroit",
    "FLL": "Fort Lauderdale", "HNL": "Honolulu", "IAD": "Washington", "IAH": "Houston", "JAX": "Jacksonville",
    "LAS": "Las Vegas", "LAX": "Los Angeles", "MCO": "Orlando", "MIA": "Miami", "MSP": "Minneapolis",
    "MSY": "New Orleans", "OGG": "Maui", "ORD": "Chicago", "PDX": "Portland", "PHL": "Philadelphia",
    "PHX": "Phoenix", "PUJ": "Punta Cana", "RDU": "Raleigh", "RSW": "Fort Myers", "SAN": "San Diego",
    "SAV": "Savannah", "SEA": "Seattle", "SFO": "San Francisco", "SJU": "San Juan", "SLC": "Salt Lake City",
    "SRQ": "Sarasota", "TPA": "Tampa", "YYZ": "Toronto", "YUL": "Montreal", "LHR": "London", "CDG": "Paris",
    "DEL": "Delhi", "BOM": "Mumbai", "MAA": "Chennai", "BLR": "Bengaluru", "HYD": "Hyderabad", "COK": "Kochi",
}


def city(code: str) -> str:
    return CITIES.get(code.upper(), code)


def destination(trip: Trip) -> str:
    """Where the trip goes: the end of the first leg."""
    legs = trip.legs()
    return legs[0][-1].dest if legs else ""


def forecast(trip: Trip, today: date) -> List[str]:
    """Daily forecast at the destination for the trip's days within the next 16 days."""
    from shield.agents.event_weather import _describe_day, enabled
    from shield.connectors import open_meteo

    on, units = enabled()
    if not on or not trip.segments or trip.start is None:
        return []
    start, end = trip.start.date(), (trip.end or trip.start).date()
    if start - today > timedelta(days=14) or end < today:
        return []
    where = trip.place or destination(trip)
    try:
        place = open_meteo.geocode(where)
        out = []
        day = max(start, today)
        while day <= min(end, today + timedelta(days=15)) and len(out) < 10:
            f = open_meteo.day_forecast(place, day)
            if f:
                out.append(f"{day.strftime('%a')} {day.strftime('%b')} {day.day}: {_describe_day(f, units)}")
            day += timedelta(days=1)
        return out
    except Exception:  # noqa: BLE001 - offline or unknown place
        return []


def tick(today: Optional[datetime] = None, push: Optional[Callable[[str, str, str], None]] = None,
         store: Optional[TripStore] = None) -> int:
    """From SHIELD's background loop: scan mail every 6 hours; send reminders that are due, once each."""
    now = today or datetime.now()
    store = store or TripStore()
    last = store.meta("scanned_at")
    if not last or now - datetime.fromisoformat(last) > timedelta(hours=6):
        try:
            scan(store, days=30)
        except Exception:  # noqa: BLE001
            logger.exception("Trip mail scan failed")
    push = push or _push
    home, drive, sent = _home_airports(), store.drive_minutes(), 0
    for trip in store.all():
        if trip.status != "booked":
            continue
        for r in reminders(trip, home, drive, _abroad(trip, home)):
            if r.at <= now < r.at + timedelta(hours=6) and not store.meta(f"sent:{r.key}"):
                store.set_meta(f"sent:{r.key}", now.isoformat(timespec="minutes"))
                # Nothing about the trip on the lock screen: details stay in the app.
                title, body = {
                    "checkin": ("Check-in is open", "Online check-in is open for an upcoming flight. Open Plans in SHIELD."),
                    "leave": ("Time to leave for the airport", "Leave now to make your flight. Details in Plans in SHIELD."),
                    "weather": ("Trip forecast", "The forecast for your trip is in Plans in SHIELD."),
                }[r.kind]
                push(title, body, "trip:" + hashlib.sha1(r.key.encode()).hexdigest()[:10])
                sent += 1
    return sent


def _push(title: str, body: str, tag: str) -> None:
    from shield.planning.plans import _push as plan_push

    plan_push(title, body, tag, "/plans")


def propose_calendar(trip: Trip) -> List[str]:
    """One calendar entry per flight, each waiting for your approval in Actions. Returns action ids."""
    from shield.actions.store import get_store
    from shield.tools.action_tools import _settings, _tz

    settings = _settings()
    if not (settings.enabled and settings.calendar):
        raise ValueError("Calendar actions are turned off in settings.")
    store, ids = get_store(), []
    for s in sorted(trip.segments, key=lambda s: s.depart):
        start = s.depart.replace(tzinfo=_tz())
        end = (s.arrive or s.depart + timedelta(hours=3)).replace(tzinfo=_tz())
        if end <= start:
            end = start + timedelta(hours=3)
        payload = {"title": f"Flight {s.number} {s.origin} → {s.dest}", "start": start.isoformat(), "end": end.isoformat(),
                   "all_day": False, "location": f"{s.origin} airport", "calendar": "",
                   "notes": (f"Confirmation {trip.code}. " if trip.code else "") + "Times are local to each airport. Added by SHIELD from the airline's email."}
        action = store.propose("calendar_create", payload, f"Add 'Flight {s.number} {s.origin} → {s.dest}' on {_when(s.depart)}",
                               provenance={"source": "trip", "trip": trip.id})
        ids.append(action.id)
    return ids


def manual(code: str, airline: str, flights: List[Dict[str, str]]) -> Trip:
    """A trip typed in by hand (when the email couldn't be read)."""
    segs = []
    for f in flights:
        number = f["number"].upper().strip()
        iata = number.split()[0] if " " in number else ""
        depart = datetime.fromisoformat(f"{f['date']}T{f['depart']}")
        arrive = datetime.fromisoformat(f"{f['date']}T{f['arrive']}") if f.get("arrive") else None
        if arrive and arrive < depart:
            arrive += timedelta(days=1)
        segs.append(Segment(airline or AIRLINES.get(iata, iata), number, f["origin"].upper(), f["dest"].upper(), depart, arrive))
    code = code.upper().strip()
    tid = f"{airline or 'trip'}:{code}".casefold() if code else "manual:" + hashlib.sha1(_seg_json(segs).encode()).hexdigest()[:10]
    return Trip(tid, code, airline, _dedupe(segs), "manual", received=datetime.now().isoformat(timespec="minutes"))


def as_dict(trip: Trip, today: date, home: List[str], drive: int, with_forecast: bool = True) -> Dict[str, Any]:
    now = datetime.combine(today, datetime.now().time())
    rem = reminders(trip, home, drive, _abroad(trip, home))
    return {
        "id": trip.id, "code": trip.code, "airline": trip.airline, "status": trip.status, "source": trip.source,
        "received": trip.received, "place": trip.place, "break_key": trip.brk_key, "note": trip.note,
        "start": trip.start.isoformat() if trip.start else "", "end": trip.end.isoformat() if trip.end else "",
        "destination": destination(trip),
        "legs": [[{"airline": s.airline, "number": s.number, "origin": s.origin, "dest": s.dest,
                   "depart": s.depart.isoformat(timespec="minutes"), "arrive": s.arrive.isoformat(timespec="minutes") if s.arrive else ""}
                  for s in leg] for leg in trip.legs()],
        "reminders": [{"kind": r.kind, "at": r.at.isoformat(timespec="minutes"), "text": r.text, "past": r.at < now}
                      for r in rem if r.kind != "weather"],
        "forecast": forecast(trip, today) if with_forecast else [],
    }


def upcoming(store: Optional[TripStore] = None, today: Optional[date] = None) -> List[Trip]:
    today = today or date.today()
    store = store or TripStore()
    return [t for t in store.all() if t.end is None or t.end.date() >= today]


def lines(trip: Trip, home: List[str], drive: int) -> List[str]:
    title = f"{trip.place or destination(trip)}" + (f" ({trip.airline}, confirmation {trip.code})" if trip.code else f" ({trip.airline})")
    out = [title + (" — the airline sent a cancellation email" if trip.status != "booked" else "")]
    for leg in trip.legs():
        for s in leg:
            arr = f" → {s.dest} {_clock_text(s.arrive)}" if s.arrive else f" → {s.dest}"
            out.append(f"  {_when(s.depart)}: {s.number} {s.origin}{arr}")
    if trip.note:
        out.append(f"  {trip.note}")
    for r in reminders(trip, home, drive, _abroad(trip, home)):
        if r.kind != "weather":
            out.append(f"  Reminder {_when(r.at)}: {r.text}")
    return out


__all__ = ["Trip", "Segment", "TripStore", "scan", "read_confirmation", "reminders", "propose_calendar", "manual"]
