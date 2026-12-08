# ruff: noqa: E501
"""The forecast for each calendar event that has an address.

"Fishing, 4:30 PM at Bass Pro Shops, Sayreville, NJ" -> "32°F, clear skies".

The town is read from the event's address ("Sayreville, NJ"); only the town
name (once, then remembered) and its coordinates go to Open-Meteo, never the
event's title, venue or street. Events without an address, birthdays and
anniversaries get no forecast. Used by calendar answers and the briefing.

Turned on with weather itself: `tools.weather.default_location` set, and
`tools.weather.event_weather` (default true).
"""

from __future__ import annotations

import re
import time
from concurrent.futures import ThreadPoolExecutor, wait
from datetime import date, datetime
from typing import Any, Dict, List, Optional, Sequence, Tuple

_COUNTRY = re.compile(r"^(united states(?: of america)?|usa|us|u\.s\.a?\.?|united kingdom|uk|england|canada|india|australia)$", re.I)
_STATE_ZIP = re.compile(r"^(?P<state>[A-Z]{2})(?:\s+\d{5}(?:-\d{4})?)?$")
_ZIP = re.compile(r"\b\d{5}(?:-\d{4})?\b|\b[A-Z]{1,2}\d[A-Z\d]?\s*\d[A-Z]{2}\b")
_LOOKUP_SECONDS = 6.0

_failed: Dict[str, float] = {}  # town -> when a lookup last failed


def enabled() -> Tuple[bool, str]:
    """(on, units)."""
    try:
        from shield.core.config import load_config

        weather = load_config().tools.weather
        on = bool(str(weather.default_location or "").strip()) and bool(
            getattr(weather, "event_weather", True)
        )
        return on, str(weather.units or "metric")
    except Exception:  # noqa: BLE001
        return False, "metric"


def town_from_location(location: str) -> Optional[str]:
    """"Bass Pro Shops, 100 Bass Pro Dr, Sayreville, NJ 08872, United States"
    -> "Sayreville, NJ". None when the location isn't an address (a room,
    "Zoom", "Home", a bare venue name)."""
    parts = [p.strip() for p in re.split(r"[,\n]", location or "") if p.strip()]
    while parts and _COUNTRY.match(parts[-1]):
        parts.pop()
    if len(parts) < 2:
        return None
    for i in range(len(parts) - 1, 0, -1):
        # A US-style "NJ" or "NJ 08872" after the town.
        state = _STATE_ZIP.match(parts[i])
        if state:
            town = parts[i - 1]
            if not re.search(r"\d", town):
                return f"{town}, {state.group('state')}"
            return None
    # Elsewhere: the last part that is a place name, not a street or postcode.
    for part in reversed(parts[1:]):
        name = _ZIP.sub("", part).strip(" ,")
        if name and not re.search(r"\d", name) and len(name) > 2:
            return name
    return None


def _temp(celsius: float, units: str) -> str:
    return f"{round(celsius * 9 / 5 + 32)}°F" if units == "imperial" else f"{round(celsius)}°C"


def _describe_hour(hour: Any, units: str) -> str:
    text = f"{_temp(hour.temp_c, units)}, {hour.description}"
    if hour.rain_chance >= 30:
        text += f", {hour.rain_chance}% chance of rain"
    return text


def _describe_day(day: Any, units: str) -> str:
    text = f"high {_temp(day.high_c, units)}, low {_temp(day.low_c, units)}, {day.description}"
    if day.rain_chance >= 30:
        text += f", {day.rain_chance}% chance of rain"
    return text


def _parse(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def forecast_for(location: str, start: Any, all_day: bool, units: str) -> Optional[str]:
    """The forecast text for one event, or None (no address, too far ahead,
    unknown town, offline)."""
    from shield.connectors import open_meteo

    town = town_from_location(location)
    if not town or time.monotonic() - _failed.get(town, -1e9) < 3600:
        return None
    when = start if isinstance(start, datetime) else _parse(start)
    if when is None:
        return None
    try:
        place = open_meteo.geocode(town)
        if all_day:
            day = open_meteo.day_forecast(place, when.date())
            return _describe_day(day, units) if day else None
        hour = open_meteo.hour_forecast(place, when)
        return _describe_hour(hour, units) if hour else None
    except open_meteo.WeatherError:
        _failed[town] = time.monotonic()
        return None


def _today() -> date:
    return date.today()


def forecasts(events: Sequence[Tuple[str, str, Any, bool]], today: Optional[date] = None) -> Dict[str, str]:
    """{key: forecast} for (key, location, start, all_day) events, looked up
    together and given up after a few seconds so answers stay quick."""
    on, units = enabled()
    if not on:
        return {}
    today = today or _today()
    wanted: List[Tuple[str, str, Any, bool]] = []
    for key, location, start, all_day in events:
        when = start if isinstance(start, datetime) else _parse(start)
        if not location or when is None:
            continue
        if not 0 <= (when.date() - today).days <= 15:
            continue
        if town_from_location(location):
            wanted.append((key, location, when, all_day))
    if not wanted:
        return {}
    pool = ThreadPoolExecutor(max_workers=4)
    try:
        futures = {
            pool.submit(forecast_for, location, when, all_day, units): key
            for key, location, when, all_day in wanted
        }
        done, _ = wait(futures, timeout=_LOOKUP_SECONDS)
        out = {}
        for future in done:
            try:
                text = future.result()
            except Exception:  # noqa: BLE001
                text = None
            if text:
                out[futures[future]] = text
        return out
    finally:
        pool.shutdown(wait=False, cancel_futures=True)
