# ruff: noqa: E501
"""Flight-price watches for school breaks and your wishlist.

For each upcoming break and each wishlist place that suits it (and has an
airport), SHIELD checks the round-trip price from your home airports on a
schedule: weekly while it's early, every few days in the booking window,
daily when the dates are close. A monthly budget of searches is never
exceeded (`shield plan budget`).

What leaves this Mac, through the network gate, to the flight-price
service: the airport codes, the two dates, the number of adults, children
and infants, and your key for that service. No names, no school, nothing
else. Without a key nothing is sent (`shield plan key`).

The service is SerpApi's Google Flights search: it returns prices, the
airline, and Google's price insight (low, typical or high, with the
typical range). Every answer is kept here as a dated observation, so
SHIELD learns the lowest price for each watch over time.
"""

from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import urllib.error
import urllib.parse
import urllib.request
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple

import tomllib

from shield.planning.breaks import Break
from shield.planning.prefs import Travellers, Wish

ENDPOINT = "https://serpapi.com/search.json"
KEYCHAIN_SERVICE = "shield-flight-prices"
DEFAULT_BUDGET = 100  # searches a month (the free plan's size)
MAX_PER_BREAK = 3  # wishlist places watched per break

Fetcher = Callable[[str], Tuple[int, bytes]]


# ---------------------------------------------------------------------------
# Where things live
# ---------------------------------------------------------------------------


def folder() -> Path:
    env = os.environ.get("SHIELD_PLANNING_DIR")
    if env:
        path = Path(env).expanduser()
    else:
        from shield.core.paths import get_config_dir

        path = get_config_dir() / "planning"
    path.mkdir(parents=True, exist_ok=True)
    os.chmod(path, 0o700)
    return path


def rules() -> Dict[str, Dict[str, int]]:
    custom = folder() / "booking.toml"
    path = custom if custom.exists() else Path(__file__).with_name("booking.toml")
    return tomllib.loads(path.read_text())


def rule_for(kind: str) -> Dict[str, int]:
    table = rules()
    if kind.startswith("trip:"):
        kind = "trip"
    return table.get(kind) or table.get("break") or {"watch_from": 120, "book_from": 75, "book_by": 30}


# ---------------------------------------------------------------------------
# The key: in the macOS Keychain (a 600 file elsewhere); never in about-me
# ---------------------------------------------------------------------------


def _key_file() -> Path:
    return folder() / "flight-prices.key"


def get_key() -> str:
    env = os.environ.get("SHIELD_FLIGHT_KEY", "").strip()
    if env:
        return env
    try:
        out = subprocess.run(["security", "find-generic-password", "-s", KEYCHAIN_SERVICE, "-w"],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0 and out.stdout.strip():
            return out.stdout.strip()
    except (OSError, subprocess.SubprocessError):
        pass
    path = _key_file()
    return path.read_text().strip() if path.exists() else ""


def set_key(key: str) -> str:
    """Store the key; returns where."""
    key = key.strip()
    try:
        out = subprocess.run(["security", "add-generic-password", "-U", "-s", KEYCHAIN_SERVICE, "-a", "shield", "-w", key],
                             capture_output=True, text=True, timeout=10)
        if out.returncode == 0:
            return "the macOS Keychain"
    except (OSError, subprocess.SubprocessError):
        pass
    path = _key_file()
    path.write_text(key)
    os.chmod(path, 0o600)
    return str(path)


def remove_key() -> None:
    try:
        subprocess.run(["security", "delete-generic-password", "-s", KEYCHAIN_SERVICE], capture_output=True, timeout=10)
    except (OSError, subprocess.SubprocessError):
        pass
    _key_file().unlink(missing_ok=True)


# ---------------------------------------------------------------------------
# Observations
# ---------------------------------------------------------------------------

_SCHEMA = """
CREATE TABLE IF NOT EXISTS checks (
  id INTEGER PRIMARY KEY,
  watch TEXT NOT NULL,
  checked_at TEXT NOT NULL,
  depart TEXT NOT NULL,
  return TEXT NOT NULL,
  origin TEXT NOT NULL,
  destination TEXT NOT NULL,
  price INTEGER,
  airline TEXT DEFAULT '',
  stops INTEGER,
  level TEXT DEFAULT '',
  typical_low INTEGER,
  typical_high INTEGER,
  preferred_price INTEGER,
  preferred_airline TEXT DEFAULT '',
  error TEXT DEFAULT '',
  picks TEXT DEFAULT '',
  seats INTEGER
);
CREATE INDEX IF NOT EXISTS checks_watch ON checks(watch, checked_at);
CREATE TABLE IF NOT EXISTS meta (key TEXT PRIMARY KEY, value TEXT);
"""

_lock = threading.Lock()


@dataclass
class Observation:
    watch: str
    checked_at: str
    depart: str
    ret: str
    origin: str
    destination: str
    price: Optional[int] = None
    airline: str = ""
    stops: Optional[int] = None
    level: str = ""
    typical_low: Optional[int] = None
    typical_high: Optional[int] = None
    preferred_price: Optional[int] = None
    preferred_airline: str = ""
    error: str = ""
    # Best price, then one per preferred airline: {"who", "price", "airline", "stops",
    # "cheaper": {"price", "airline", "stops"} or None}. Nonstop first; a connection
    # only when no nonstop exists or it is cheaper than the nonstop.
    picks: List[Dict[str, Any]] = field(default_factory=list)
    seats: Optional[int] = None


def _load_picks(text: Optional[str]) -> List[Dict[str, Any]]:
    try:
        got = json.loads(text) if text else []
    except ValueError:
        return []
    return [g for g in got if isinstance(g, dict)] if isinstance(got, list) else []


class FareStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or folder() / "fares.db"
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        have = {r[1] for r in self._conn.execute("PRAGMA table_info(checks)")}
        for col, kind in (("picks", "TEXT DEFAULT ''"), ("seats", "INTEGER")):
            if col not in have:  # a fares.db from before these columns
                self._conn.execute(f"ALTER TABLE checks ADD COLUMN {col} {kind}")
        os.chmod(self.path, 0o600)

    def add(self, o: Observation) -> None:
        with _lock, self._conn:
            self._conn.execute(
                "INSERT INTO checks (watch, checked_at, depart, return, origin, destination, price, airline, stops, level,"
                " typical_low, typical_high, preferred_price, preferred_airline, error, picks, seats)"
                " VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (o.watch, o.checked_at, o.depart, o.ret, o.origin, o.destination, o.price, o.airline, o.stops, o.level,
                 o.typical_low, o.typical_high, o.preferred_price, o.preferred_airline, o.error,
                 json.dumps(o.picks) if o.picks else "", o.seats))

    def history(self, watch: str) -> List[Observation]:
        rows = self._conn.execute("SELECT * FROM checks WHERE watch = ? ORDER BY checked_at", (watch,)).fetchall()
        return [Observation(r["watch"], r["checked_at"], r["depart"], r["return"], r["origin"], r["destination"], r["price"],
                            r["airline"], r["stops"], r["level"], r["typical_low"], r["typical_high"], r["preferred_price"],
                            r["preferred_airline"], r["error"], _load_picks(r["picks"]), r["seats"]) for r in rows]

    def used_this_month(self, today: date) -> int:
        row = self._conn.execute("SELECT COUNT(*) FROM checks WHERE substr(checked_at, 1, 7) = ?", (today.isoformat()[:7],)).fetchone()
        return int(row[0])

    def meta(self, key: str) -> str:
        row = self._conn.execute("SELECT value FROM meta WHERE key = ?", (key,)).fetchone()
        return row[0] if row else ""

    def set_meta(self, key: str, value: str) -> None:
        with _lock, self._conn:
            self._conn.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (key, value))

    def budget(self) -> int:
        return int(self.meta("budget") or DEFAULT_BUDGET)


# ---------------------------------------------------------------------------
# Watches: which trips to price
# ---------------------------------------------------------------------------


@dataclass
class Watch:
    brk: Break
    wish: Wish
    depart: date
    ret: date
    origins: List[str]

    @property
    def id(self) -> str:
        return f"{self.brk.key}:{self.wish.place.casefold()}:{self.depart.isoformat()}:{self.ret.isoformat()}"

    @property
    def nights(self) -> int:
        return (self.ret - self.depart).days


def default_dates(brk: Break, wish: Wish) -> Tuple[date, date]:
    """A trip's own dates; else the longest trip the wish wants that fits the break, from its first day."""
    if brk.preferred:
        return brk.preferred
    length = min(brk.days, wish.max_days)
    return brk.start, brk.start + timedelta(days=length - 1)


def _dates_key(brk: Break, wish: Wish) -> str:
    return f"dates:{brk.key}:{wish.place.casefold()}"


def _fits(brk: Break, wish: Wish, depart: date, ret: date) -> bool:
    days = (ret - depart).days + 1
    return brk.start <= depart <= ret <= brk.end and wish.min_days <= days <= max(wish.max_days, wish.min_days)


def trip_dates(brk: Break, wish: Wish, store: Optional["FareStore"] = None) -> Tuple[date, date]:
    """The dates you chose for this trip ("Use these dates"), else the default."""
    try:
        store = store or (FareStore() if (folder() / "fares.db").exists() else None)
        chosen = store.meta(_dates_key(brk, wish)) if store else ""
        if chosen:
            depart, ret = (date.fromisoformat(x) for x in chosen.split(","))
            if _fits(brk, wish, depart, ret):
                return depart, ret
    except (ValueError, OSError, sqlite3.Error):
        pass
    return default_dates(brk, wish)


def choose_dates(store: "FareStore", brk: Break, wish: Wish, depart: date, ret: date) -> None:
    """Watch these dates for this trip from now on (the default dates clear the choice)."""
    if not _fits(brk, wish, depart, ret):
        raise ValueError(f"{depart} to {ret} isn't inside {brk.name} for a {wish.min_days}-{wish.max_days} day trip.")
    store.set_meta(_dates_key(brk, wish), "" if (depart, ret) == default_dates(brk, wish) else f"{depart},{ret}")


def date_options(brk: Break, wish: Wish, current: Tuple[date, date], limit: int = 4) -> List[Tuple[date, date]]:
    """Other dates inside the break (no school missed): the same length shifted first, then a day shorter or longer."""
    cur_len = (current[1] - current[0]).days + 1
    pairs = []
    for length in range(max(1, wish.min_days), min(max(wish.max_days, wish.min_days), brk.days) + 1):
        day = brk.start
        while day + timedelta(days=length - 1) <= brk.end:
            pairs.append((day, day + timedelta(days=length - 1)))
            day += timedelta(days=1)
    pairs = [p for p in pairs if p != current]
    pairs.sort(key=lambda p: (abs((p[1] - p[0]).days + 1 - cur_len), abs((p[0] - current[0]).days), p[0]))
    return pairs[:limit]


def check_dates(watch: "Watch", travellers: Travellers, preferred: List[str], store: "FareStore", today: date,
                limit: int = 4, get: Optional["Fetcher"] = None, key: Optional[str] = None) -> List[Tuple["Watch", "Observation"]]:
    """Price other dates for one trip now, within the monthly budget. Each date pair is one search."""
    key = get_key() if key is None else key
    if not key:
        raise ValueError("Price checks are off: add a flight-price key on the Mac with shield plan key.")
    left = store.budget() - store.used_this_month(today)
    options = date_options(watch.brk, watch.wish, (watch.depart, watch.ret), limit)[:max(0, left)]
    if not options:
        raise ValueError("No searches left this month (shield plan budget to raise it)." if left <= 0 else "No other dates fit inside this break.")
    out = []
    for depart, ret in options:
        alt = Watch(watch.brk, watch.wish, depart, ret, watch.origins)
        out.append((alt, _search(alt, travellers, preferred, store, today, get or fetch, key)))
    return out


def _search(watch: "Watch", travellers: Travellers, preferred: List[str], store: "FareStore", today: date,
            get: "Fetcher", key: str) -> "Observation":
    """One search for one trip, stored (it counts against the month's budget)."""
    try:
        status, body = get(request_url(watch, travellers, key))
    except Exception as exc:  # noqa: BLE001
        status, body = 0, json.dumps({"error": f"couldn't reach the service ({type(exc).__name__})"}).encode()
    if status not in (200, 0) and not body:
        body = json.dumps({"error": f"HTTP {status}"}).encode()
    stamp = datetime.combine(today, datetime.now().time()).isoformat(timespec="seconds")
    obs = parse(body, watch, preferred, stamp, seats=travellers.seats)
    store.add(obs)
    return obs


FAR_AHEAD = 330  # airlines sell about 11 months ahead


def check_now(watch: "Watch", travellers: Travellers, preferred: List[str], store: "FareStore", today: date,
              get: Optional["Fetcher"] = None, key: Optional[str] = None) -> "Observation":
    """Price one trip now, because you asked: one search from the month's budget, even if it was checked
    recently or is earlier than SHIELD would start watching it."""
    key = get_key() if key is None else key
    if not key:
        raise ValueError("Price checks are off: add a flight-price key on the Mac with shield plan key.")
    days = (watch.depart - today).days
    if days <= 0:
        raise ValueError("That trip has already started.")
    if days > FAR_AHEAD:
        raise ValueError("Airlines don't sell seats that far ahead yet (about 11 months). SHIELD starts checking on its own later.")
    if store.meta(f"booked:{watch.brk.key}"):
        raise ValueError("You've booked this break, so its prices aren't checked any more.")
    if store.used_this_month(today) >= store.budget():
        raise ValueError("No searches left this month (shield plan budget to raise it).")
    return _search(watch, travellers, preferred, store, today, get or fetch, key)


def date_results(watch: "Watch", store: "FareStore", today: date, days: int = 7) -> List[Dict[str, Any]]:
    """The latest price for this trip's dates and each other date pair checked in the last *days* days."""
    since = (today - timedelta(days=days)).isoformat()
    rows = []
    pairs = [(watch.depart, watch.ret)] + date_options(watch.brk, watch.wish, (watch.depart, watch.ret), limit=50)
    for depart, ret in pairs:
        alt = Watch(watch.brk, watch.wish, depart, ret, watch.origins)
        latest = next((o for o in reversed(store.history(alt.id)) if o.checked_at[:10] >= since), None)
        if latest is None:
            continue
        best = latest.picks[0] if latest.picks else {"price": latest.price, "airline": latest.airline, "stops": latest.stops, "cheaper": None}
        rows.append({"depart": depart.isoformat(), "return": ret.isoformat(), "days": (ret - depart).days + 1,
                     "price": best.get("price"), "airline": best.get("airline", ""), "stops": best.get("stops"),
                     "cheaper": best.get("cheaper"), "error": latest.error, "checked_at": latest.checked_at,
                     "current": (depart, ret) == (watch.depart, watch.ret),
                     "default": (depart, ret) == default_dates(watch.brk, watch.wish)})
    return rows if len(rows) > 1 else []


def watches(breaks: List[Break], wishes: List[Wish], origins: List[str], store: Optional["FareStore"] = None) -> List[Watch]:
    out = []
    if not origins:
        return out
    for brk in breaks:
        fitting = [w for w in wishes if w.flies and w.suits(brk.kind, brk.days)][:MAX_PER_BREAK]
        for wish in fitting:
            depart, ret = trip_dates(brk, wish, store)
            out.append(Watch(brk, wish, depart, ret, origins))
    return out


def interval_days(watch: Watch, today: date) -> float:
    """How often to check: weekly early, every 3 days in the window, daily close in."""
    rule = rule_for(watch.brk.kind)
    days_to = (watch.depart - today).days
    if days_to > rule["book_from"]:
        return 7
    if days_to > rule["book_by"]:
        return 3
    return 1


def due(watch_list: List[Watch], store: FareStore, today: date, now: Optional[datetime] = None,
        every: bool = False) -> List[Watch]:
    """Watches to check now, keeping within the month's budget (every: all being watched, however recent)."""
    now = now or datetime.now()
    active = [w for w in watch_list if 0 < (w.depart - today).days <= rule_for(w.brk.kind)["watch_from"]
              and not store.meta(f"booked:{w.brk.key}")]  # booked: no more checks for that break
    if not active:
        return []
    budget, used = store.budget(), store.used_this_month(today)
    planned = sum(30 / interval_days(w, today) for w in active)
    stretch = max(1.0, planned / max(1, budget * 0.9))  # spread checks out if they'd exceed the budget
    out = []
    for w in sorted(active, key=lambda w: w.depart):
        last = next((o for o in reversed(store.history(w.id))), None)
        if last is not None and not every:
            age = (now - datetime.fromisoformat(last.checked_at)).total_seconds() / 86400
            if age < interval_days(w, today) * stretch:
                continue
        if used + len(out) >= budget:
            break
        out.append(w)
    return out


# ---------------------------------------------------------------------------
# The search
# ---------------------------------------------------------------------------


def request_url(watch: Watch, travellers: Travellers, key: str = "") -> str:
    params = {
        "engine": "google_flights",
        "departure_id": ",".join(watch.origins),
        "arrival_id": ",".join(watch.wish.airports),
        "outbound_date": watch.depart.isoformat(),
        "return_date": watch.ret.isoformat(),
        "type": "1",
        "adults": str(max(1, travellers.adults)),
        "currency": "USD",
        "hl": "en",
        "gl": "us",
    }
    if travellers.children:
        params["children"] = str(travellers.children)
    if travellers.infants:
        params["infants_on_lap"] = str(travellers.infants)
    if key:
        params["api_key"] = key
    return ENDPOINT + "?" + urllib.parse.urlencode(params)


def shown_url(url: str) -> str:
    """The request as it can be shown or logged: without the key."""
    parts = urllib.parse.urlsplit(url)
    query = [(k, v) for k, v in urllib.parse.parse_qsl(parts.query) if k != "api_key"]
    return urllib.parse.urlunsplit(parts._replace(query=urllib.parse.urlencode(query)))


def fetch(url: str, timeout: float = 60.0) -> Tuple[int, bytes]:
    from shield.security import egress

    request = urllib.request.Request(url, headers={"Accept": "application/json", "User-Agent": "SHIELD/1 (flight prices)"})
    with egress.purpose("flight prices"):
        try:
            with urllib.request.urlopen(request, timeout=timeout) as response:  # noqa: S310 - fixed https endpoint
                return response.status, response.read()
        except urllib.error.HTTPError as exc:
            return exc.code, exc.read() if exc.fp else b""


def _int(value: Any) -> Optional[int]:
    try:
        return int(round(float(value)))
    except (TypeError, ValueError):
        return None


def _clock(stamp: Any) -> str:
    """"2027-04-10 08:15" -> "8:15 AM"."""
    m = re.search(r"(\d{1,2}):(\d{2})\s*$", str(stamp or ""))
    if not m:
        return ""
    h, mi = int(m.group(1)), m.group(2)
    return f"{(h % 12) or 12}:{mi} {'AM' if h < 12 else 'PM'}"


def _flight(option: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """One option of the answer: price (round trip, everyone), airlines, and the
    outbound flight's times, length and layovers."""
    price = _int(option.get("price"))
    legs = [leg for leg in option.get("flights") or [] if isinstance(leg, dict)]
    if price is None or not legs:
        return None
    names: List[str] = []
    for leg in legs:
        name = str(leg.get("airline", "")).strip()
        if name and name not in names:
            names.append(name)
    via = []
    for lay in option.get("layovers") or []:
        if isinstance(lay, dict):
            via.append({"id": str(lay.get("id") or lay.get("name") or "")[:40], "minutes": _int(lay.get("duration")),
                        "overnight": bool(lay.get("overnight"))})
    first = legs[0].get("departure_airport") or {}
    last = legs[-1].get("arrival_airport") or {}
    minutes = _int(option.get("total_duration"))
    if minutes is None:
        parts = [_int(leg.get("duration")) for leg in legs] + [v["minutes"] for v in via]
        minutes = sum(parts) if all(x is not None for x in parts) else None  # type: ignore[misc]
    return {"price": price, "airlines": names, "stops": len(legs) - 1, "via": via, "minutes": minutes,
            "leave": _clock(first.get("time") if isinstance(first, dict) else ""),
            "arrive": _clock(last.get("time") if isinstance(last, dict) else ""),
            "from": str(first.get("id", "")) if isinstance(first, dict) else ""}


def _all_on(flight: Dict[str, Any], airline: str) -> bool:
    """Every leg is flown by this airline ("United" matches "United Airlines", not "American, United")."""
    want = airline.casefold().strip()
    return bool(want) and bool(flight["airlines"]) and all(re.search(rf"\b{re.escape(want)}\b", a.casefold()) for a in flight["airlines"])


def _pick(who: str, flights: List[Dict[str, Any]]) -> Dict[str, Any]:
    """Nonstop first; a connection only if there is no nonstop or it costs less."""
    def show(f: Optional[Dict[str, Any]]) -> Optional[Dict[str, Any]]:
        if f is None:
            return None
        return {"price": f["price"], "airline": " + ".join(f["airlines"]), "stops": f["stops"], "via": f["via"],
                "minutes": f["minutes"], "leave": f["leave"], "arrive": f["arrive"], "from": f["from"]}

    nonstop = min((f for f in flights if f["stops"] == 0), key=lambda f: f["price"], default=None)
    connecting = min((f for f in flights if f["stops"] > 0), key=lambda f: f["price"], default=None)
    main = nonstop or connecting
    cheaper = connecting if nonstop and connecting and connecting["price"] < nonstop["price"] else None
    out: Dict[str, Any] = {"who": who, "price": None, "airline": "", "stops": None, "cheaper": show(cheaper)}
    if main:
        out.update(show(main) or {})
    return out


def parse(body: bytes, watch: Watch, preferred: List[str], checked_at: str, seats: Optional[int] = None) -> Observation:
    """One observation from the service's answer: the best price and one per preferred
    airline (nonstop first), and the price insight. Prices are for all the seats asked for."""
    o = Observation(watch.id, checked_at, watch.depart.isoformat(), watch.ret.isoformat(),
                    ",".join(watch.origins), ",".join(watch.wish.airports), seats=seats)
    try:
        data = json.loads(body.decode("utf-8", "replace"))
    except ValueError:
        o.error = "the answer wasn't JSON"
        return o
    if not isinstance(data, dict):
        o.error = "unexpected answer"
        return o
    if data.get("error"):
        o.error = str(data["error"])[:200]
        return o
    options = [x for x in (data.get("best_flights") or []) + (data.get("other_flights") or []) if isinstance(x, dict)]
    flights = [f for x in options if (f := _flight(x)) is not None]
    if flights:
        best = _pick("Best price", flights)
        o.picks = [best] + [_pick(name, [f for f in flights if _all_on(f, name)]) for name in preferred]
        o.price, o.airline, o.stops = best["price"], best["airline"], best["stops"]
        on_preferred = [p for p in o.picks[1:] if p["price"] is not None]
        if on_preferred:
            top = min(on_preferred, key=lambda p: p["price"])
            o.preferred_price, o.preferred_airline = top["price"], top["who"]
    insight = data.get("price_insights") or {}
    if isinstance(insight, dict):
        o.level = str(insight.get("price_level") or "").casefold()
        rng = insight.get("typical_price_range") or []
        if isinstance(rng, list) and len(rng) == 2:
            o.typical_low, o.typical_high = _int(rng[0]), _int(rng[1])
        if o.price is None:
            o.price = _int(insight.get("lowest_price"))
    if o.price is None and not o.error:
        o.error = "no flights in the answer"
    return o


# ---------------------------------------------------------------------------
# Advice: is now a good time to book?
# ---------------------------------------------------------------------------


@dataclass
class Advice:
    status: str  # not checked | early | watch | good | high | book now | unavailable
    headline: str
    window: str
    latest: Optional[Observation] = None
    lowest: Optional[int] = None
    details: List[str] = field(default_factory=list)


def _money(n: Optional[int]) -> str:
    return f"${n:,}" if n is not None else "?"


def _on(day: date) -> str:
    return f"{day.strftime('%b')} {day.day}"


def book_when(watch: Watch, today: date) -> str:
    """One short sentence: the best time to book this trip."""
    rule = rule_for(watch.brk.kind)
    opens = watch.depart - timedelta(days=rule["book_from"])
    closes = watch.depart - timedelta(days=rule["book_by"])
    if closes < today:
        return f"The usual time to book has passed ({_on(closes)}): book soon."
    if opens <= today:
        return f"Now is the best time to book, until {_on(closes)}."
    return f"Best time to book: {_on(opens)} to {_on(closes)}."


def advise(watch: Watch, history: List[Observation], today: date) -> Advice:
    rule = rule_for(watch.brk.kind)
    opens = watch.depart - timedelta(days=rule["book_from"])
    closes = watch.depart - timedelta(days=rule["book_by"])
    window = (f"Best time to book (rule of thumb for {watch.brk.kind}): {_on(opens)} to {_on(closes)}"
              if closes >= today else f"The usual booking window closed on {_on(closes)}")
    good = [o for o in history if o.price is not None and not o.error]
    if not good:
        last_error = next((o.error for o in reversed(history) if o.error), "")
        if last_error:
            return Advice("unavailable", f"Last check failed: {last_error}", window)
        starts = watch.depart - timedelta(days=rule["watch_from"])
        when = f"from {_on(starts)}" if starts > today else "at the next check"
        return Advice("not checked", f"Prices will be checked {when}.", window)
    latest, lowest = good[-1], min(o.price for o in good)  # type: ignore[type-var]
    days_to = (watch.depart - today).days
    details = fare_lines(latest)
    if latest.typical_low and latest.typical_high:
        details.append(f"Typical for these dates: {_money(latest.typical_low)} to {_money(latest.typical_high)}")
    if len(good) > 1:
        details.append(f"Lowest SHIELD has seen: {_money(lowest)} ({len(good)} checks)")
    below = latest.typical_low is not None and latest.price is not None and latest.price < latest.typical_low
    highest = max(o.price for o in good)  # type: ignore[type-var]
    # "lowest seen" only means something if prices have been clearly higher before
    at_low = len(good) >= 3 and latest.price is not None and latest.price <= lowest * 1.02 and highest >= latest.price * 1.05
    if latest.level == "low" or below or at_low:
        why = "below the typical range" if below or latest.level == "low" else "the lowest seen so far"
        status, head = "good", f"Good time to book: {_money(latest.price)} is {why}."
    elif days_to <= rule["book_by"]:
        status, head = "book now", f"Book soon: {days_to} days to go, and prices for school-break dates usually rise from here."
    elif days_to > rule["book_from"]:
        status, head = "early", f"Early: {_money(latest.price)}. SHIELD keeps watching and tells you about a drop."
    elif latest.level == "high":
        status, head = "high", f"High right now ({_money(latest.price)}): wait if you can, and book by {_on(closes)}."
    else:
        status, head = "watch", f"Typical price ({_money(latest.price)}): keep watching; book by {_on(closes)}."
    return Advice(status, head, window, latest, lowest, details)


def _stops(n: Optional[int]) -> str:
    if n is None:
        return ""
    return "nonstop" if n == 0 else f"{n} stop{'s' * (n != 1)}"


def _each(price: int, seats: Optional[int]) -> str:
    return f" (about {_money(round(price / seats))} each)" if seats and seats > 1 else ""


def _hm(minutes: Optional[int]) -> str:
    if not minutes:
        return ""
    h, m = divmod(int(minutes), 60)
    return f"{h}h {m:02d}m" if h else f"{m}m"


def _trip(f: Dict[str, Any]) -> str:
    """"leaves EWR 8:15 AM, lands 12:20 PM, 4h 05m" plus where it stops and for how long."""
    bits = []
    if f.get("leave"):
        bits.append(f"leaves {f['from'] + ' ' if f.get('from') else ''}{f['leave']}"
                    + (f", lands {f['arrive']}" if f.get("arrive") else ""))
    if f.get("minutes"):
        bits.append(f"{_hm(f['minutes'])} in all" if f.get("stops") else _hm(f["minutes"]))
    for v in f.get("via") or []:
        wait = f" ({_hm(v.get('minutes'))}{', overnight' if v.get('overnight') else ''})" if v.get("minutes") else ""
        if v.get("id"):
            bits.append(f"change in {v['id']}{wait}")
    return ", ".join(bits)


def _option(label: str, f: Dict[str, Any], seats: Optional[int], save: Optional[int] = None) -> str:
    line = f"{label}: {_money(f['price'])} for {'all ' + str(seats) if seats and seats > 1 else 'everyone'}{_each(f['price'], seats)}"
    if save:
        line += f", {_money(save)} less"
    trip = _trip(f)
    return line + (f"; {trip}" if trip else "")


def fare_lines(o: Observation) -> List[str]:
    """One line per option, round trip, prices for everyone: the cheapest nonstop,
    a cheaper connection if there is one, then each preferred airline."""
    if not o.picks:  # a check from before picks were kept
        if o.price is None:
            return []
        out = [f"Cheapest: {_money(o.price)} round trip for everyone on {o.airline or 'the cheapest airline'}"
               + (f", {_stops(o.stops)}" if o.stops is not None else "")]
        if o.preferred_price is not None and o.preferred_airline:
            out.append(f"{o.preferred_airline}: {_money(o.preferred_price)}")
        return out
    out: List[str] = []
    best, rest = o.picks[0], o.picks[1:]
    if best.get("price") is not None:
        if best["stops"] == 0:
            out.append(_option(f"Nonstop on {best['airline']}", best, o.seats))
        else:
            out.append(_option(f"No nonstop; cheapest is {_stops(best['stops'])} on {best['airline']}", best, o.seats))
        c = best.get("cheaper")
        if c:
            out.append(_option(f"With {_stops(c['stops'])} on {c['airline']}", c, o.seats, save=best["price"] - c["price"]))
    for p in rest:
        if p.get("price") is None:
            out.append(f"{p['who']}: no flights on these dates")
        elif best.get("price") is not None and p["price"] == best["price"] and p["stops"] == best["stops"] and \
                re.search(rf"\b{re.escape(p['who'].casefold())}\b", best["airline"].casefold()):
            out.append(f"{p['who']}: that's the nonstop above" if p["stops"] == 0 else f"{p['who']}: same as above")
        else:
            label = f"{p['who']} nonstop" if p["stops"] == 0 else f"{p['who']}, {_stops(p['stops'])} (no nonstop)"
            out.append(_option(label, p, o.seats))
            c = p.get("cheaper")
            if c:
                out.append(_option(f"{p['who']} with {_stops(c['stops'])}", c, o.seats, save=p["price"] - c["price"]))
    return out


def _search_link(watch: Watch) -> str:
    """A Google Flights search you open yourself (SHIELD doesn't send it)."""
    q = f"Flights from {'/'.join(watch.origins)} to {'/'.join(watch.wish.airports)} on {watch.depart.isoformat()} through {watch.ret.isoformat()}"
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q)


# ---------------------------------------------------------------------------
# One pass: from the background loop, or `shield plan check`
# ---------------------------------------------------------------------------


def check(watch_list: List[Watch], travellers: Travellers, preferred: List[str], store: FareStore, today: date,
          get: Optional[Fetcher] = None, key: Optional[str] = None, log: Optional[Callable[[str], None]] = None,
          every: bool = False) -> List[Tuple[Watch, Observation]]:
    key = get_key() if key is None else key
    if not key:
        return []
    get = get or fetch
    out = []
    for watch in due(watch_list, store, today, every=every):
        url = request_url(watch, travellers, key)
        if log:
            log(shown_url(url))
        try:
            status, body = get(url)
        except Exception as exc:  # noqa: BLE001 - try again next time
            status, body = 0, json.dumps({"error": f"couldn't reach the service ({type(exc).__name__})"}).encode()
        if status not in (200, 0) and not body:
            body = json.dumps({"error": f"HTTP {status}"}).encode()
        obs = parse(body, watch, preferred, datetime.now().isoformat(timespec="seconds"), seats=travellers.seats)
        store.add(obs)
        out.append((watch, obs))
    return out


def alerts(watch_list: List[Watch], store: FareStore, today: date) -> List[Tuple[Watch, Advice]]:
    """Watches worth a notification now: newly a good price, or time to book. Once each."""
    out = []
    for watch in watch_list:
        history = store.history(watch.id)
        advice = advise(watch, history, today)
        if advice.status not in ("good", "book now") or advice.latest is None:
            continue
        key = f"alerted:{watch.id}:{advice.status}"
        previous = store.meta(key)
        price = advice.latest.price or 0
        if previous and price >= int(previous) * 0.95:  # already told; only a further 5% drop is news
            continue
        store.set_meta(key, str(price))
        out.append((watch, advice))
    return out


def tick_due(store: FareStore, every_hours: float = 6) -> bool:
    last = float(store.meta("ticked_at") or 0)
    if time.time() - last < every_hours * 3600:
        return False
    store.set_meta("ticked_at", str(time.time()))
    return True
