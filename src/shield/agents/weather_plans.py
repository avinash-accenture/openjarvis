# ruff: noqa: E501
"""'What's the weather on Saturday, and will it affect my plans?'

Answered without the model: the forecast for that day (Open-Meteo) next to
that day's calendar events, with a note on each plan the weather could
touch (outdoor events in rain, any travel in snow or storms). The calendar is
read and compared on the Mac; only your town's coordinates are sent.
"""

from __future__ import annotations

import re
from datetime import date, datetime
from typing import Any, List, Optional, Tuple

WEATHER_WORDS = re.compile(
    r"\b(weather|forecast|rain(?:ing|y)?|snow(?:ing|y)?|umbrella|temperature|"
    r"sunny|storms?|stormy|windy|how (?:hot|cold|warm))\b",
    re.IGNORECASE,
)
_PLANS_WORDS = re.compile(
    r"\b(plans?|affect|impact|calendar|schedule|events?|meetings?|appointments?|"
    r"what i(?:'m| am) doing|anything on|outdoors?|cancel)\b",
    re.IGNORECASE,
)
_OUTDOOR = re.compile(
    r"\b(park|picnic|bbq|barbecue|cookout|hike|hiking|trail|walk|run|running|race|"
    r"marathon|5k|10k|soccer|football|baseball|softball|cricket|rugby|tennis|golf|"
    r"pickleball|game|match|practice|beach|garden|gardening|yard|pool|swim|bike|"
    r"cycling|ride|festival|fair|market|farmers|outdoors?|outside|zoo|camp|camping|"
    r"fishing|boat|sail|ski|skating|parade|concert in|stadium|field|playground|"
    r"wedding|graduation|hunt|patio|rooftop|kayak|climb)\b",
    re.IGNORECASE,
)
_TRAVEL = re.compile(
    r"\b(flight|fly|airport|drive|driving|road trip|trip|train|commute|pick ?up|"
    r"drop ?off|travel|visit|move|moving)\b",
    re.IGNORECASE,
)
_PLACE_IN_QUESTION = re.compile(
    r"\b(?:in|at|for|near)\s+([A-Z][A-Za-z.'-]+(?:[ -][A-Z][A-Za-z.'-]+)*(?:,\s*[A-Z][A-Za-z]+)?)"
)
_NOT_PLACES = {
    "monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday",
    "today", "tomorrow", "tonight", "january", "february", "march", "april", "may",
    "june", "july", "august", "september", "october", "november", "december", "the",
}


# "Write a haiku about rain" is writing, not a forecast question.
_CREATIVE = re.compile(r"^(?:please\s+|can you\s+|could you\s+)?(?:write|compose|make up)\b"
                       r"|\b(?:poem|haiku|story|song|limerick|joke|essay)\b", re.I)


def wants_weather(question: str) -> bool:
    return bool(WEATHER_WORDS.search(question)) and not _CREATIVE.search(question)


def _place_from_question(question: str) -> Optional[str]:
    for match in _PLACE_IN_QUESTION.finditer(question):
        candidate = match.group(1).strip(" ,.")
        if candidate.split()[0].lower() not in _NOT_PLACES:
            return candidate
    return None


def _settings() -> Tuple[str, str]:
    try:
        from shield.core.config import load_config

        weather = load_config().tools.weather
        return str(weather.default_location or "").strip(), str(weather.units or "metric")
    except Exception:  # noqa: BLE001
        return "", "metric"


def _temp(celsius: float, units: str) -> str:
    if units == "imperial":
        return f"{round(celsius * 9 / 5 + 32)}°F"
    return f"{round(celsius)}°C"


def _wind(kmh: float, units: str) -> str:
    return f"{round(kmh / 1.609)} mph" if units == "imperial" else f"{round(kmh)} km/h"


def _amount(mm: float, units: str) -> str:
    if units == "imperial":
        return f"{mm / 25.4:.1f} in"
    return f"{mm:.0f} mm" if mm >= 1 else f"{mm:.1f} mm"


def _day_name(day: date, today: date) -> str:
    if day == today:
        return "Today"
    if (day - today).days == 1:
        return "Tomorrow"
    return f"{day.strftime('%A')}, {day.strftime('%B')} {day.day}"


def _conditions(forecast: Any, units: str) -> List[str]:
    """Short notes on anything that could change plans, worst first."""
    from shield.connectors.open_meteo import FREEZING_CODES, SNOW_CODES, STORM_CODES

    notes = []
    if forecast.code in STORM_CODES:
        notes.append("thunderstorms")
    if forecast.code in SNOW_CODES or forecast.snowfall_cm >= 0.5:
        notes.append(f"snow (about {forecast.snowfall_cm:.0f} cm)" if forecast.snowfall_cm >= 1 else "snow")
    if forecast.code in FREEZING_CODES:
        notes.append("icy conditions")
    if forecast.rain_chance >= 50 or forecast.precipitation_mm >= 3:
        notes.append("rain likely")
    elif forecast.rain_chance >= 30:
        notes.append("a chance of showers")
    if forecast.wind_kmh >= 40:
        notes.append(f"strong wind (up to {_wind(forecast.wind_kmh, units)})")
    if forecast.high_c >= 32:
        notes.append(f"heat (up to {_temp(forecast.high_c, units)})")
    if forecast.low_c <= -8:
        notes.append(f"bitter cold (down to {_temp(forecast.low_c, units)})")
    return notes


def _event_note(doc: Any, forecast: Any, notes: List[str], units: str) -> Tuple[str, bool]:
    """(note, affected) for one calendar event."""
    from shield.connectors.open_meteo import SNOW_CODES, STORM_CODES

    meta = doc.metadata or {}
    text = f"{doc.title} {meta.get('location', '')}"
    outdoor = bool(_OUTDOOR.search(text))
    travel = bool(_TRAVEL.search(text)) or bool(meta.get("location"))
    start = _parse(meta.get("start", ""))
    hours = []
    if start and not meta.get("all_day"):
        end = _parse(meta.get("end", "")) or start
        hours = list(range(start.hour, max(start.hour, end.hour - (1 if end.minute == 0 and end.hour > start.hour else 0)) + 1))
    rain_then = max((forecast.hourly_rain_chance.get(h, 0) for h in hours), default=forecast.rain_chance)
    snow_then = any(forecast.hourly_code.get(h) in SNOW_CODES for h in hours) if hours else forecast.code in SNOW_CODES
    storm_then = any(forecast.hourly_code.get(h) in STORM_CODES for h in hours) if hours else forecast.code in STORM_CODES
    when = "around then" if hours else "that day"
    if outdoor:
        if storm_then:
            return f"looks outdoors, and thunderstorms are possible {when}. Have a backup plan.", True
        if snow_then:
            return f"looks outdoors, and snow is expected {when}. Dress warmly or check it's still on.", True
        if rain_then >= 50:
            return f"looks outdoors, and rain is likely {when} ({rain_then}%). Take waterproofs or check it's still on.", True
        if rain_then >= 30:
            return f"looks outdoors; there's a {rain_then}% chance of showers {when}. An umbrella would help.", True
        if forecast.wind_kmh >= 40:
            return "looks outdoors, and it'll be windy.", True
        if forecast.high_c >= 32:
            return "looks outdoors in the heat. Bring water and shade.", True
        if forecast.low_c <= -8:
            return "looks outdoors in bitter cold. Wrap up.", True
        return "looks outdoors, and the weather should be fine.", False
    if travel and (snow_then or storm_then or "icy conditions" in notes):
        return "allow extra travel time: the roads may be slow.", True
    if travel and rain_then >= 50:
        return "rain likely when you set off; take an umbrella.", True
    return "indoors, so it shouldn't be affected.", False


def _parse(value: Any) -> Optional[datetime]:
    try:
        return datetime.fromisoformat(str(value))
    except ValueError:
        return None


def answer(question: str, today: date, fast_answer: Any) -> Optional[Any]:
    """A FastAnswer for a weather question, or None if it isn't one."""
    if not wants_weather(question):
        return None
    from shield.agents.fast_path import date_range

    span = date_range(question, today)
    day = span[0] if span else today
    if span and span[1] != span[0] and re.search(r"\bweekend\b", question, re.I):
        # "this weekend": the Saturday; ask about Sunday separately.
        day = span[0]
    home, units = _settings()
    place_name = _place_from_question(question) or home
    if not place_name:
        return fast_answer(
            "I don't know your town yet, so I can't check the weather. In "
            "Terminal on the Mac run:\n"
            "shield config set tools.weather.default_location \"Boston, MA\"\n"
            "(your own town), and for °F: shield config set tools.weather.units imperial",
            "weather",
        )
    from shield.connectors import open_meteo

    try:
        place = open_meteo.geocode(place_name)
        forecast = open_meteo.day_forecast(place, day)
    except open_meteo.WeatherError as exc:
        return fast_answer(f"I couldn't get the forecast: {exc}. Is the Mac online?", "weather")
    if forecast is None:
        return fast_answer(
            f"I can only see the forecast {open_meteo.FORECAST_DAYS} days ahead; "
            f"{_day_name(day, today)} is too far out.",
            "weather",
        )
    notes = _conditions(forecast, units)
    rain = f", {forecast.rain_chance}% chance of rain" if forecast.rain_chance >= 20 else ""
    if forecast.precipitation_mm >= 1:
        rain += f" (about {_amount(forecast.precipitation_mm, units)})"
    head = (
        f"{_day_name(day, today)} in {forecast.place}: {forecast.description}, "
        f"high {_temp(forecast.high_c, units)}, low {_temp(forecast.low_c, units)}{rain}"
    )
    if forecast.wind_kmh >= 30:
        head += f", wind up to {_wind(forecast.wind_kmh, units)}"
    head += "."
    lines = [head]
    sources: List[str] = []
    if _PLANS_WORDS.search(question) or span is not None:
        from shield.tools.digest_collect import is_special_event
        from shield.tools.personal_data import event_id, events_between

        try:
            events = [d for d in events_between(day, day) if not is_special_event(d)]
        except (PermissionError, RuntimeError) as exc:
            lines.append(f"I couldn't read your calendar: {exc}")
            events = None
        if events is not None and not events:
            if _PLANS_WORDS.search(question):
                lines.append("You have nothing on your calendar that day, so nothing to rearrange.")
        elif events:
            affected = 0
            lines.append("Your plans:")
            for doc in events:
                meta = doc.metadata or {}
                start = _parse(meta.get("start", ""))
                slot = "All day" if meta.get("all_day") or not start else start.strftime("%-I:%M %p").replace(":00 ", " ")
                note, hit = _event_note(doc, forecast, notes, units)
                affected += hit
                where = f" @ {meta['location']}" if meta.get("location") else ""
                lines.append(f"- {slot}: {doc.title}{where} [{event_id(doc.doc_id)}]: {note}")
                sources.append(event_id(doc.doc_id))
            if affected:
                lines.append(
                    f"So the weather could affect {affected} of your {len(events)} plan{'s' if len(events) != 1 else ''}."
                    if len(events) > 1
                    else "So yes, the weather could affect it."
                )
            else:
                lines.append("None of your plans look weather-sensitive.")
    return fast_answer("\n".join(lines), "weather", sources)
