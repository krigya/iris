"""Weather from open-meteo.com (free, no account). Only the city in IRIS_CITY is ever sent."""
import json
import os
import time
import urllib.parse
import urllib.request
from datetime import datetime

CITY = os.getenv("IRIS_CITY", "London")
_cache = {"when": 0.0, "data": None, "place": None}
KINDS = ((0, 0, "clear"), (1, 2, "partly cloudy"), (3, 3, "cloudy"), (45, 48, "foggy"), (51, 57, "drizzly"), (61, 67, "rainy"),
         (71, 77, "snowy"), (80, 82, "showery"), (85, 86, "snowy"), (95, 99, "stormy"))
RAIN = 50                          # % chance that counts as "rain"


def _get(url: str, **q):
    with urllib.request.urlopen(f"{url}?{urllib.parse.urlencode(q)}", timeout=5) as r:
        return json.load(r)


def forecast() -> dict:
    """The raw forecast for today and tomorrow, at most 20 minutes old."""
    if _cache["data"] and time.time() - _cache["when"] < 1200:
        return _cache["data"]
    if not _cache["place"]:
        found = _get("https://geocoding-api.open-meteo.com/v1/search", name=CITY, count=1).get("results")
        if not found:
            raise ValueError(f"no such city: {CITY}")
        _cache["place"] = found[0]["latitude"], found[0]["longitude"]
    lat, lon = _cache["place"]
    _cache["data"] = _get("https://api.open-meteo.com/v1/forecast", latitude=lat, longitude=lon, timezone="auto", forecast_days=2,
                          current="temperature_2m,weather_code", daily="temperature_2m_max,temperature_2m_min,weather_code",
                          hourly="precipitation_probability")
    _cache["when"] = time.time()
    return _cache["data"]


def kind(code: int) -> str:
    return next((name for a, b, name in KINDS if a <= code <= b), "mixed")


def _hour(h: int) -> str:
    return "midnight" if h % 24 == 0 else "noon" if h == 12 else f"{h % 12} {'am' if h < 12 else 'pm'}"


def rain(day: int = 0, now: datetime | None = None, data: dict | None = None) -> str:
    """'rain likely from 2 pm to 5 pm', or '' if it should stay dry (for what's left of the day)."""
    chance = (data or forecast())["hourly"]["precipitation_probability"][24 * day:24 * day + 24]
    first = (now or datetime.now()).hour if day == 0 else 7
    wet = [h for h in range(first, len(chance)) if (chance[h] or 0) >= RAIN]
    if not wet:
        return ""
    end = wet[0]
    while end + 1 in wet:
        end += 1
    start = "now" if day == 0 and wet[0] == first else f"from {_hour(wet[0])}"
    return f"rain likely {start}" + (f" until {_hour(end + 1)}" if end < 23 else " for the rest of the day")


def summary(day: int = 0) -> str:
    d = forecast()
    high, low, code = (round(d["daily"][k][day]) for k in ("temperature_2m_max", "temperature_2m_min", "weather_code"))
    wet = rain(day)
    start = (f"{round(d['current']['temperature_2m'])} degrees and {kind(d['current']['weather_code'])} now, high of {high}" if day == 0
             else f"Tomorrow looks {kind(code)}, {low} to {high} degrees")
    return f"{start}, " + (wet if wet else "and it should stay dry") + "."
