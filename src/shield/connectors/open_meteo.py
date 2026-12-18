# ruff: noqa: E501
"""Weather forecasts from Open-Meteo: free, no account and no API key.

Privacy: nothing is sent until you set your town
(``shield config set tools.weather.default_location "Boston, MA"``). Then
only the town name (once, to find its coordinates) and those coordinates go
to open-meteo.com. Your calendar, mail and questions never leave the Mac;
SHIELD compares the forecast with your plans locally.
"""

from __future__ import annotations

import json
import time
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path
from typing import Any, Dict, Optional, Tuple

import httpx

_GEOCODE_URL = "https://geocoding-api.open-meteo.com/v1/search"
_FORECAST_URL = "https://api.open-meteo.com/v1/forecast"
FORECAST_DAYS = 16
_CACHE_SECONDS = 1800

# WMO weather codes -> words.
_CODES = {
    0: "clear skies",
    1: "mostly clear",
    2: "partly cloudy",
    3: "overcast",
    45: "fog",
    48: "freezing fog",
    51: "light drizzle",
    53: "drizzle",
    55: "heavy drizzle",
    56: "freezing drizzle",
    57: "heavy freezing drizzle",
    61: "light rain",
    63: "rain",
    65: "heavy rain",
    66: "freezing rain",
    67: "heavy freezing rain",
    71: "light snow",
    73: "snow",
    75: "heavy snow",
    77: "snow grains",
    80: "light showers",
    81: "showers",
    82: "heavy showers",
    85: "snow showers",
    86: "heavy snow showers",
    95: "thunderstorms",
    96: "thunderstorms with hail",
    99: "severe thunderstorms with hail",
}
SNOW_CODES = {71, 73, 75, 77, 85, 86}
STORM_CODES = {95, 96, 99}
FREEZING_CODES = {48, 56, 57, 66, 67}


class WeatherError(RuntimeError):
    """The forecast couldn't be fetched (offline, unknown town, ...)."""


@dataclass
class Place:
    name: str
    latitude: float
    longitude: float
    country_code: str = ""


@dataclass
class DayForecast:
    day: date
    place: str
    code: int
    high_c: float
    low_c: float
    rain_chance: int  # %
    precipitation_mm: float
    snowfall_cm: float
    wind_kmh: float
    hourly_rain_chance: Dict[int, int] = field(default_factory=dict)  # hour -> %
    hourly_code: Dict[int, int] = field(default_factory=dict)

    @property
    def description(self) -> str:
        return _CODES.get(self.code, "mixed conditions")


def _get_json(url: str, params: Dict[str, Any]) -> Dict[str, Any]:
    from shield.security.egress import purpose

    try:
        with purpose("weather: town or coordinates only"):
            response = httpx.get(url, params=params, timeout=10)
        response.raise_for_status()
        return response.json()
    except (httpx.HTTPError, ValueError) as exc:
        raise WeatherError("couldn't reach the weather service") from exc


def _place_cache_path() -> Path:
    from shield.core.paths import get_config_dir

    return get_config_dir() / "weather_places.json"


def geocode(name: str) -> Place:
    """Coordinates for a town name; remembered so it's looked up once."""
    key = name.strip().lower()
    path = _place_cache_path()
    try:
        cached = json.loads(path.read_text())
    except (OSError, ValueError):
        cached = {}
    if key in cached:
        return Place(**cached[key])
    # Open-Meteo matches the town alone: "Boston, MA" -> "Boston", then the
    # rest picks between same-named towns.
    town, _, rest = name.partition(",")
    data = _get_json(_GEOCODE_URL, {"name": town.strip(), "count": 10, "language": "en", "format": "json"})
    results = data.get("results") or []
    if not results:
        raise WeatherError(f"couldn't find a town called {name!r}")
    hint = rest.strip().lower()

    def score(r: Dict[str, Any]) -> Tuple[int, int]:
        fields = " ".join(str(r.get(k, "")) for k in ("admin1", "admin2", "country", "country_code")).lower()
        abbrev = _US_STATES.get(hint.upper(), "").lower()
        matched = bool(hint) and (hint in fields or (abbrev and abbrev in fields))
        return (0 if matched or not hint else 1, -int(r.get("population") or 0))

    best = sorted(results, key=score)[0]
    label = ", ".join(p for p in (best.get("name"), best.get("admin1")) if p)
    place = Place(label, float(best["latitude"]), float(best["longitude"]), str(best.get("country_code", "")))
    cached[key] = place.__dict__
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(cached, indent=1))
    except OSError:
        pass
    return place


_forecast_cache: Dict[Tuple[float, float], Tuple[float, Dict[str, Any]]] = {}


def _forecast_data(place: Place) -> Dict[str, Any]:
    key = (round(place.latitude, 3), round(place.longitude, 3))
    hit = _forecast_cache.get(key)
    if hit and time.monotonic() - hit[0] < _CACHE_SECONDS:
        return hit[1]
    data = _get_json(
        _FORECAST_URL,
        {
            "latitude": place.latitude,
            "longitude": place.longitude,
            "daily": "weather_code,temperature_2m_max,temperature_2m_min,"
            "precipitation_probability_max,precipitation_sum,snowfall_sum,wind_speed_10m_max",
            "hourly": "precipitation_probability,weather_code,temperature_2m",
            "timezone": "auto",
            "forecast_days": FORECAST_DAYS,
        },
    )
    _forecast_cache[key] = (time.monotonic(), data)
    return data


def day_forecast(place: Place, day: date) -> Optional[DayForecast]:
    """The forecast for *day*, or None if it's outside the next 16 days."""
    data = _forecast_data(place)
    daily = data.get("daily") or {}
    days = daily.get("time") or []
    iso = day.isoformat()
    if iso not in days:
        return None
    i = days.index(iso)

    def pick(name: str, default: float = 0.0) -> float:
        values = daily.get(name) or []
        value = values[i] if i < len(values) else None
        return float(value) if value is not None else default

    hourly = data.get("hourly") or {}
    rain_by_hour: Dict[int, int] = {}
    code_by_hour: Dict[int, int] = {}
    for stamp, chance, code in zip(
        hourly.get("time") or [],
        hourly.get("precipitation_probability") or [],
        hourly.get("weather_code") or [],
    ):
        if str(stamp).startswith(iso):
            hour = int(str(stamp)[11:13])
            rain_by_hour[hour] = int(chance or 0)
            code_by_hour[hour] = int(code or 0)
    return DayForecast(
        day=day,
        place=place.name,
        code=int(pick("weather_code")),
        high_c=pick("temperature_2m_max"),
        low_c=pick("temperature_2m_min"),
        rain_chance=int(pick("precipitation_probability_max")),
        precipitation_mm=pick("precipitation_sum"),
        snowfall_cm=pick("snowfall_sum"),
        wind_kmh=pick("wind_speed_10m_max"),
        hourly_rain_chance=rain_by_hour,
        hourly_code=code_by_hour,
    )


_US_STATES = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "FL": "Florida", "GA": "Georgia",
    "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois", "IN": "Indiana", "IA": "Iowa",
    "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana", "ME": "Maine", "MD": "Maryland",
    "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota", "MS": "Mississippi",
    "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada", "NH": "New Hampshire",
    "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York", "NC": "North Carolina",
    "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon", "PA": "Pennsylvania",
    "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota", "TN": "Tennessee",
    "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia", "WA": "Washington",
    "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming", "DC": "District of Columbia",
}


@dataclass
class HourForecast:
    """Conditions at one hour of one day, in the place's own time."""

    temp_c: float
    code: int
    rain_chance: int

    @property
    def description(self) -> str:
        return _CODES.get(self.code, "mixed conditions")


def hour_forecast(place: Place, when: datetime) -> Optional[HourForecast]:
    """The forecast for the hour *when* starts in, or None if outside the
    forecast (past, or more than 16 days ahead). A timezone-aware *when* is
    converted to the place's own time."""
    data = _forecast_data(place)
    zone = data.get("timezone")
    if when.tzinfo is not None and zone:
        try:
            from zoneinfo import ZoneInfo

            when = when.astimezone(ZoneInfo(str(zone)))
        except Exception:  # noqa: BLE001
            pass
    stamp = when.strftime("%Y-%m-%dT%H:00")
    hourly = data.get("hourly") or {}
    times = hourly.get("time") or []
    if stamp not in times:
        return None
    i = times.index(stamp)

    def pick(name: str) -> Optional[float]:
        values = hourly.get(name) or []
        return values[i] if i < len(values) else None

    temp = pick("temperature_2m")
    if temp is None:
        return None
    return HourForecast(
        temp_c=float(temp),
        code=int(pick("weather_code") or 0),
        rain_chance=int(pick("precipitation_probability") or 0),
    )
