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
  error TEXT DEFAULT ''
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


class FareStore:
    def __init__(self, path: Optional[Path] = None) -> None:
        self.path = path or folder() / "fares.db"
        self._conn = sqlite3.connect(str(self.path), check_same_thread=False)
        self._conn.row_factory = sqlite3.Row
        self._conn.executescript(_SCHEMA)
        os.chmod(self.path, 0o600)

    def add(self, o: Observation) -> None:
        with _lock, self._conn:
            self._conn.execute(
                "INSERT INTO checks (watch, checked_at, depart, return, origin, destination, price, airline, stops, level,"
                " typical_low, typical_high, preferred_price, preferred_airline, error) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (o.watch, o.checked_at, o.depart, o.ret, o.origin, o.destination, o.price, o.airline, o.stops, o.level,
                 o.typical_low, o.typical_high, o.preferred_price, o.preferred_airline, o.error))

    def history(self, watch: str) -> List[Observation]:
        rows = self._conn.execute("SELECT * FROM checks WHERE watch = ? ORDER BY checked_at", (watch,)).fetchall()
        return [Observation(r["watch"], r["checked_at"], r["depart"], r["return"], r["origin"], r["destination"], r["price"],
                            r["airline"], r["stops"], r["level"], r["typical_low"], r["typical_high"], r["preferred_price"],
                            r["preferred_airline"], r["error"]) for r in rows]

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


def trip_dates(brk: Break, wish: Wish) -> Tuple[date, date]:
    """The longest trip the wish wants that fits the break, from its first day."""
    length = min(brk.days, wish.max_days)
    return brk.start, brk.start + timedelta(days=length - 1)


def watches(breaks: List[Break], wishes: List[Wish], origins: List[str]) -> List[Watch]:
    out = []
    if not origins:
        return out
    for brk in breaks:
        fitting = [w for w in wishes if w.flies and w.suits(brk.kind, brk.days)][:MAX_PER_BREAK]
        for wish in fitting:
            depart, ret = trip_dates(brk, wish)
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


def due(watch_list: List[Watch], store: FareStore, today: date, now: Optional[datetime] = None) -> List[Watch]:
    """Watches to check now, keeping within the month's budget."""
    now = now or datetime.now()
    active = [w for w in watch_list if 0 < (w.depart - today).days <= rule_for(w.brk.kind)["watch_from"]]
    if not active:
        return []
    budget, used = store.budget(), store.used_this_month(today)
    planned = sum(30 / interval_days(w, today) for w in active)
    stretch = max(1.0, planned / max(1, budget * 0.9))  # spread checks out if they'd exceed the budget
    out = []
    for w in sorted(active, key=lambda w: w.depart):
        last = next((o for o in reversed(store.history(w.id))), None)
        if last is not None:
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


def parse(body: bytes, watch: Watch, preferred: List[str], checked_at: str) -> Observation:
    """One observation from the service's answer (cheapest option, cheapest on a preferred airline, the price insight)."""
    o = Observation(watch.id, checked_at, watch.depart.isoformat(), watch.ret.isoformat(),
                    ",".join(watch.origins), ",".join(watch.wish.airports))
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
    priced = [(p, x) for x in options if (p := _int(x.get("price"))) is not None]
    wanted = [a.casefold() for a in preferred]
    if priced:
        price, best = min(priced, key=lambda t: t[0])
        legs = [leg for leg in best.get("flights") or [] if isinstance(leg, dict)]
        names = []
        for leg in legs:
            name = str(leg.get("airline", "")).strip()
            if name and name not in names:
                names.append(name)
        o.price, o.airline, o.stops = price, " + ".join(names), max(0, len(legs) - 1)
        on_preferred = [(p, x) for p, x in priced
                        if any(str(leg.get("airline", "")).casefold() in wanted for leg in x.get("flights") or [] if isinstance(leg, dict))]
        if on_preferred:
            pp, px = min(on_preferred, key=lambda t: t[0])
            o.preferred_price = pp
            o.preferred_airline = next((str(leg.get("airline")) for leg in px.get("flights") or []
                                        if isinstance(leg, dict) and str(leg.get("airline", "")).casefold() in wanted), "")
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
    details = [f"{_money(latest.price)} round trip for everyone on {latest.airline or 'the cheapest airline'}"
               + (f", {latest.stops} stop{'s' * (latest.stops != 1)}" if latest.stops else ", nonstop" if latest.stops == 0 else "")]
    if latest.preferred_price is not None and latest.preferred_airline and latest.preferred_airline.casefold() not in latest.airline.casefold():
        details.append(f"{_money(latest.preferred_price)} on {latest.preferred_airline} (your preferred airline)")
    if latest.typical_low and latest.typical_high:
        details.append(f"Typical for these dates: {_money(latest.typical_low)} to {_money(latest.typical_high)}")
    if len(good) > 1:
        details.append(f"Lowest SHIELD has seen: {_money(lowest)} ({len(good)} checks)")
    below = latest.typical_low is not None and latest.price is not None and latest.price < latest.typical_low
    at_low = len(good) >= 3 and latest.price is not None and latest.price <= lowest * 1.02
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


def _search_link(watch: Watch) -> str:
    """A Google Flights search you open yourself (SHIELD doesn't send it)."""
    q = f"Flights from {'/'.join(watch.origins)} to {'/'.join(watch.wish.airports)} on {watch.depart.isoformat()} through {watch.ret.isoformat()}"
    return "https://www.google.com/travel/flights?q=" + urllib.parse.quote(q)


# ---------------------------------------------------------------------------
# One pass: from the background loop, or `shield plan check`
# ---------------------------------------------------------------------------


def check(watch_list: List[Watch], travellers: Travellers, preferred: List[str], store: FareStore, today: date,
          get: Optional[Fetcher] = None, key: Optional[str] = None, log: Optional[Callable[[str], None]] = None) -> List[Tuple[Watch, Observation]]:
    key = get_key() if key is None else key
    if not key:
        return []
    get = get or fetch
    out = []
    for watch in due(watch_list, store, today):
        url = request_url(watch, travellers, key)
        if log:
            log(shown_url(url))
        try:
            status, body = get(url)
        except Exception as exc:  # noqa: BLE001 - try again next time
            status, body = 0, json.dumps({"error": f"couldn't reach the service ({type(exc).__name__})"}).encode()
        if status not in (200, 0) and not body:
            body = json.dumps({"error": f"HTTP {status}"}).encode()
        obs = parse(body, watch, preferred, datetime.now().isoformat(timespec="seconds"))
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
