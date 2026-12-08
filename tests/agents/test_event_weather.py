# ruff: noqa: E501
"""The forecast at each calendar event that has an address."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from shield.agents import event_weather, fast_path
from shield.agents.briefing_builder import _event_phrase
from shield.connectors import open_meteo

TODAY = date(2026, 12, 4)  # Friday
SUN = "2026-12-06"


def _payload() -> dict:
    days = [f"2026-12-{d:02d}" for d in range(4, 20)]
    hours = [f"{d}T{h:02d}:00" for d in days for h in range(24)]
    return {
        "timezone": "America/New_York",
        "daily": {
            "time": days,
            "weather_code": [0] * 16,
            "temperature_2m_max": [3.0] * 16,
            "temperature_2m_min": [-4.0] * 16,
            "precipitation_probability_max": [0] * 16,
            "precipitation_sum": [0.0] * 16,
            "snowfall_sum": [0.0] * 16,
            "wind_speed_10m_max": [10.0] * 16,
        },
        "hourly": {
            "time": hours,
            "temperature_2m": [0.0 if t == f"{SUN}T16:00" else 5.0 for t in hours],
            "weather_code": [0] * len(hours),
            "precipitation_probability": [0] * len(hours),
        },
    }


@pytest.fixture
def weather(monkeypatch, tmp_path):
    calls = []

    def fake_get(url, params):
        calls.append((url, dict(params)))
        if "geocoding" in url:
            return {"results": [
                {"name": "Sayreville", "admin1": "New Jersey", "country_code": "US", "latitude": 40.46, "longitude": -74.36, "population": 45000},
            ]}
        return _payload()

    monkeypatch.setattr(open_meteo, "_get_json", fake_get)
    monkeypatch.setattr(open_meteo, "_place_cache_path", lambda: tmp_path / "places.json")
    open_meteo._forecast_cache.clear()
    event_weather._failed.clear()
    monkeypatch.setattr(event_weather, "enabled", lambda: (True, "imperial"))
    monkeypatch.setattr(event_weather, "_today", lambda: TODAY)
    return calls


def _event(title, start, location="", all_day=False, calendar="Home"):
    return SimpleNamespace(
        doc_id=f"cal-{title}",
        title=title,
        content="",
        metadata={"start": start, "end": start, "location": location, "all_day": all_day, "calendar": calendar},
    )


@pytest.fixture
def sunday(monkeypatch):
    events = [
        _event("Fishing gear shopping", f"{SUN}T16:30:00-05:00", "Bass Pro Shops\n100 Bass Pro Dr, Sayreville, NJ 08872, United States"),
        _event("Call with Sam", f"{SUN}T10:00:00-05:00", "Zoom"),
    ]
    monkeypatch.setattr("shield.tools.personal_data.events_between", lambda a, b: events)
    return events


@pytest.mark.parametrize(
    ("location", "town"),
    [
        ("Bass Pro Shops, Sayreville, NJ", "Sayreville, NJ"),
        ("Bass Pro Shops\n100 Bass Pro Dr, Sayreville, NJ 08872, United States", "Sayreville, NJ"),
        ("1 Main St, Boston, MA 02110", "Boston, MA"),
        ("Main St Dental, 12 High St, Leeds LS1 4AP, UK", "Leeds"),
        ("Zoom", None),
        ("Conference Room 4B", None),
        ("Riverside Park", None),
        ("Room 2, Building 5", None),
    ],
)
def test_town_from_address(location, town) -> None:
    assert event_weather.town_from_location(location) == town


def test_calendar_answer_has_forecast_at_the_event(weather, sunday) -> None:
    result = fast_path.answer("what are my calendar events this Sunday", today=TODAY)
    assert result.intent == "calendar"
    lines = result.text.splitlines()
    shop = next(line for line in lines if "Bass Pro" in line)
    assert result.text.startswith("There are 2 upcoming events on Sun:")
    assert "- 4:30p: Fishing gear shopping at Bass Pro Shops, 100 Bass Pro Dr, Sayreville, NJ 08872, United States [e" in shop
    assert shop.endswith(". The forecast is 32°F with clear skies")  # 0°C at 4 PM there
    zoom = next(line for line in lines if "Zoom" in line)
    assert "forecast" not in zoom  # not an address


def test_only_the_town_is_sent(weather, sunday) -> None:
    fast_path.answer("what are my calendar events this Sunday", today=TODAY)
    sent = " ".join(str(v) for _, params in weather for v in params.values())
    assert "Sayreville" in sent
    for private in ("Bass Pro", "Fishing", "100 Bass Pro Dr", "08872", "Zoom"):
        assert private not in sent


def test_off_without_weather_set_up(monkeypatch, sunday) -> None:
    monkeypatch.setattr(event_weather, "enabled", lambda: (False, "metric"))
    text = fast_path.answer("what are my calendar events this Sunday", today=TODAY).text
    assert "forecast" not in text


def test_birthdays_get_no_forecast(weather, monkeypatch) -> None:
    from shield.tools import digest_collect

    birthday = _event("Mom's Birthday", SUN, "Sayreville, NJ", all_day=True, calendar="Birthdays")
    monkeypatch.setattr(digest_collect, "is_special_event", lambda d: d.title.endswith("Birthday"))
    monkeypatch.setattr("shield.tools.personal_data.events_between", lambda a, b: [birthday])
    text = fast_path.answer("what's on my calendar this Sunday", today=TODAY).text
    assert "forecast" not in text


def test_unknown_town_or_offline_just_skips(monkeypatch, tmp_path, sunday) -> None:
    def down(url, params):
        raise open_meteo.WeatherError("couldn't reach the weather service")

    monkeypatch.setattr(open_meteo, "_get_json", down)
    monkeypatch.setattr(open_meteo, "_place_cache_path", lambda: tmp_path / "p.json")
    monkeypatch.setattr(event_weather, "enabled", lambda: (True, "imperial"))
    event_weather._failed.clear()
    text = fast_path.answer("what are my calendar events this Sunday", today=TODAY).text
    assert "Bass Pro" in text and "forecast" not in text


def test_briefing_speaks_the_forecast(weather) -> None:
    events = [{
        "doc_id": "cal-1", "title": "Fishing gear shopping", "start": f"{SUN}T16:30:00-05:00", "end": "",
        "all_day": False, "location": "Bass Pro Shops, Sayreville, NJ", "calendar": "Home",
    }]
    from shield.tools.digest_collect import _add_event_weather

    _add_event_weather(events)
    assert events[0]["weather"] == "32°F, clear skies"
    phrase = _event_phrase(events[0], TODAY)
    assert phrase.endswith("at Bass Pro Shops, Sayreville, NJ. Forecast there: 32 degrees, clear skies.")


def test_model_calendar_tool_includes_forecast(weather, sunday, monkeypatch) -> None:
    from shield.tools import personal_data
    from shield.tools.personal_data import GetCalendarEventsTool

    monkeypatch.setattr(personal_data, "_events_between", lambda a, b: sunday)

    content = GetCalendarEventsTool().execute(start_date=SUN, end_date=SUN).content
    assert "forecast there: 32°F, clear skies" in content
