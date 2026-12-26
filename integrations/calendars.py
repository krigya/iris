"""Calendar feeds: UCL timetable + Moodle (private .ics links in .env) + Google Calendar (if connected).
Feeds are re-downloaded at most every 30 minutes."""
import os
import re
import time
import urllib.request
from datetime import date, datetime, timedelta

import icalendar
import recurring_ical_events

import config  # noqa: F401  (loads .env)

FEEDS = {
    "UCL timetable": os.getenv("IRIS_TIMETABLE_ICS", ""),
    "Moodle": os.getenv("IRIS_MOODLE_ICS", ""),
}
REFRESH = 1800
_cache: dict[str, tuple[float, icalendar.Calendar]] = {}


def _fetch(name: str, url: str):
    hit = _cache.get(name)
    if hit and time.time() - hit[0] < REFRESH:
        return hit[1]
    url = url.replace("webcal://", "https://", 1)
    req = urllib.request.Request(url, headers={"User-Agent": "Mozilla/5.0 Iris"})
    with urllib.request.urlopen(req, timeout=20) as r:
        cal = icalendar.Calendar.from_ical(r.read())
    _cache[name] = (time.time(), cal)
    return cal


def _local(dt) -> tuple[datetime, bool]:
    """Convert an ics date/datetime to a local naive datetime. Returns (datetime, all_day)."""
    if isinstance(dt, datetime):
        if dt.tzinfo:
            dt = dt.astimezone().replace(tzinfo=None)
        return dt, False
    if isinstance(dt, date):
        return datetime(dt.year, dt.month, dt.day), True
    return datetime.now(), False


def events_between(start: datetime, end: datetime) -> tuple[list[dict], list[str]]:
    """All events from every connected calendar. Returns (events, errors)."""
    events, errors = [], []
    for name, url in FEEDS.items():
        if not url:
            continue
        try:
            cal = _fetch(name, url)
            for ev in recurring_ical_events.of(cal).between(start, end):
                s, all_day = _local(ev.get("DTSTART").dt)
                e, _ = _local(ev.get("DTEND").dt) if ev.get("DTEND") else (s, all_day)
                events.append({"source": name, "title": str(ev.get("SUMMARY", "")).strip(),
                               "start": s, "end": e, "all_day": all_day,
                               "location": str(ev.get("LOCATION", "") or "").strip()})
        except Exception as ex:
            errors.append(f"{name}: {ex.__class__.__name__}")

    try:
        from . import google
        if google.connected():
            events += google.calendar_events(start, end)
    except Exception as ex:
        errors.append(f"Google Calendar: {ex.__class__.__name__}")

    seen, once = set(), []
    for e in sorted(events, key=lambda e: e["start"]):         # the timetable lists one class several times
        if (key := (e["title"], e["start"], e["end"])) not in seen:
            seen.add(key)
            once.append(e)
    events = once
    return events, errors


def short_title(title: str) -> str:
    """'Waves, Optics and Acoustics Level 4 [Lecture]' -> 'Waves, Optics and Acoustics'."""
    return re.sub(r"\s+(?:Level \d+)?\s*(?:\[[^\]]*\])?\s*$", "", title).strip() or title


def is_deadline(ev: dict) -> bool:
    t = ev["title"].lower()
    return ev["source"] == "Moodle" or any(w in t for w in ("due", "deadline", "submission", "submit"))


def fmt(ev: dict, with_day: bool = False) -> str:
    day = f"{ev['start']:%a %d %b} " if with_day else ""
    when = "all day" if ev["all_day"] else f"{ev['start']:%H:%M}" + (
        f"-{ev['end']:%H:%M}" if ev["end"] > ev["start"] else "")
    where = f" @ {ev['location']}" if ev["location"] else ""
    return f"- {day}{when}: {ev['title']}{where} [{ev['source']}]"


def connected_sources() -> list[str]:
    names = [n for n, u in FEEDS.items() if u]
    try:
        from . import google
        if google.connected():
            names.append("Google Calendar")
    except Exception:
        pass
    return names
