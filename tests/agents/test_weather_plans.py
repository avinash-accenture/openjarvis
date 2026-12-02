# ruff: noqa: E501
"""Weather for a day, compared with that day's plans."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from shield.agents import fast_path, weather_plans
from shield.connectors import open_meteo

TODAY = date(2026, 12, 2)  # Wednesday
SAT = "2026-12-05"


def _forecast_payload(rain_at_10: int = 80, code: int = 63) -> dict:
    days = [f"2026-12-{d:02d}" for d in range(2, 18)]
    hours = [f"{SAT}T{h:02d}:00" for h in range(24)]
    return {
        "daily": {
            "time": days,
            "weather_code": [code if d == SAT else 1 for d in days],
            "temperature_2m_max": [12.0] * 16,
            "temperature_2m_min": [4.0] * 16,
            "precipitation_probability_max": [rain_at_10 if d == SAT else 0 for d in days],
            "precipitation_sum": [6.0 if d == SAT else 0 for d in days],
            "snowfall_sum": [0.0] * 16,
            "wind_speed_10m_max": [20.0] * 16,
        },
        "hourly": {
            "time": hours,
            "precipitation_probability": [rain_at_10 if 9 <= h <= 12 else 10 for h in range(24)],
            "weather_code": [code if 9 <= h <= 12 else 2 for h in range(24)],
        },
    }


@pytest.fixture
def weather(monkeypatch, tmp_path):
    calls = []

    def fake_get(url, params):
        calls.append((url, dict(params)))
        if "geocoding" in url:
            return {"results": [
                {"name": "Boston", "admin1": "England", "country_code": "GB", "latitude": 52.9, "longitude": -0.02, "population": 35000},
                {"name": "Boston", "admin1": "Massachusetts", "country_code": "US", "latitude": 42.36, "longitude": -71.06, "population": 650000},
            ]}
        return _forecast_payload()

    monkeypatch.setattr(open_meteo, "_get_json", fake_get)
    monkeypatch.setattr(open_meteo, "_place_cache_path", lambda: tmp_path / "places.json")
    open_meteo._forecast_cache.clear()
    monkeypatch.setattr(weather_plans, "_settings", lambda: ("Boston, MA", "imperial"))
    return calls


def _event(title, start, end=None, location="", all_day=False):
    return SimpleNamespace(
        doc_id=f"cal-{title}",
        title=title,
        content="",
        metadata={"start": start, "end": end or start, "location": location, "all_day": all_day},
    )


@pytest.fixture
def saturday(monkeypatch):
    events = [
        _event("Soccer practice", f"{SAT}T10:00:00", f"{SAT}T11:30:00", "Riverside Park"),
        _event("Dinner with Priya", f"{SAT}T19:00:00", f"{SAT}T21:00:00"),
    ]
    monkeypatch.setattr("shield.tools.personal_data.events_between", lambda a, b: events)
    return events


def test_weather_and_plans(weather, saturday) -> None:
    result = fast_path.answer(
        "What is the weather this saturday and will it affect my plans for that day", today=TODAY
    )
    assert result.intent == "weather"
    text = result.text
    assert text.startswith("Saturday, December 5 in Boston, Massachusetts: rain, high 54°F, low 39°F, 80% chance of rain")
    assert "Soccer practice @ Riverside Park" in text and "rain is likely around then (80%)" in text
    assert "Dinner with Priya" in text and "shouldn't be affected" in text
    assert "could affect 1 of your 2 plans" in text
    assert len(result.sources) == 2


def test_only_coordinates_leave_the_mac(weather, saturday) -> None:
    fast_path.answer("will it rain on Saturday? Any effect on my plans?", today=TODAY)
    forecast = [p for url, p in weather if "forecast" in url]
    assert forecast and set(forecast[0]) >= {"latitude", "longitude"}
    sent = " ".join(str(v) for _, p in weather for v in p.values())
    assert "Soccer" not in sent and "Priya" not in sent and "plans" not in sent


def test_town_is_looked_up_once(weather, saturday) -> None:
    fast_path.answer("weather tomorrow", today=TODAY)
    fast_path.answer("weather on Saturday", today=TODAY)
    assert sum("geocoding" in url for url, _ in weather) == 1


def test_no_town_set_explains_how(monkeypatch) -> None:
    monkeypatch.setattr(weather_plans, "_settings", lambda: ("", "metric"))
    result = fast_path.answer("what's the weather tomorrow?", today=TODAY)
    assert result.intent == "weather"
    assert "tools.weather.default_location" in result.text


def test_too_far_ahead(weather) -> None:
    result = fast_path.answer("weather on 2027-02-01", today=TODAY)
    assert "16 days ahead" in result.text


def test_offline(monkeypatch, tmp_path) -> None:
    def down(url, params):
        raise open_meteo.WeatherError("couldn't reach the weather service")

    monkeypatch.setattr(open_meteo, "_get_json", down)
    monkeypatch.setattr(open_meteo, "_place_cache_path", lambda: tmp_path / "p.json")
    monkeypatch.setattr(weather_plans, "_settings", lambda: ("Leeds", "metric"))
    result = fast_path.answer("weather today", today=TODAY)
    assert "couldn't get the forecast" in result.text


def test_town_named_in_question(weather, monkeypatch) -> None:
    monkeypatch.setattr("shield.tools.personal_data.events_between", lambda a, b: [])
    fast_path.answer("what's the weather in London on Saturday?", today=TODAY)
    assert any(p.get("name") == "London" for url, p in weather if "geocoding" in url)


def test_email_about_weather_is_still_mail() -> None:
    assert weather_plans.wants_weather("any email about the weather?")
    # Mail words win: handled by the mail path, not here.
