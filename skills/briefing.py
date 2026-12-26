"""The morning briefing: weather, today's timetable, what's due. Built by code from real data, so nothing's invented.
Said once a day when he first sits down (see voice/loop.py), or whenever he asks."""
from datetime import datetime, timedelta

import config
from . import skill


def _join(items: list[str]) -> str:
    return items[0] if len(items) == 1 else ", ".join(items[:-1]) + " and " + items[-1]


def _at(t: datetime) -> str:
    return t.strftime("%I:%M %p").lstrip("0").replace(":00", "").lower()


def build(now: datetime | None = None) -> str:
    now = now or datetime.now()
    day = now.replace(hour=0, minute=0, second=0, microsecond=0)
    parts = ["Morning." if 4 <= now.hour < 12 else "Afternoon." if 12 <= now.hour < 18 else "Evening."]
    try:
        from integrations import weather
        wet, d = weather.rain(0, now), weather.forecast()
        high = round(d["daily"]["temperature_2m_max"][0])
        parts.append(f"{wet[0].upper() + wet[1:]}, high of {high}." if wet else f"Dry today, high of {high}.")
    except Exception as e:
        config.log(f"[briefing] weather: {type(e).__name__}: {e}")
    try:
        from integrations import calendars
        if calendars.connected_sources():
            events, errors = calendars.events_between(day, day + timedelta(days=3))
            due = [e for e in events if calendars.is_deadline(e) and e["start"] >= now]
            today = [e for e in events if e["start"].date() == now.date() and not calendars.is_deadline(e)
                     and (e["all_day"] or e["end"] > now)]
            if today:
                shown = [calendars.short_title(e["title"]) + ("" if e["all_day"] else f" at {_at(e['start'])}") for e in today[:4]]
                parts.append(f"You've got {_join(shown)}" + (f", plus {len(today) - 4} more" if len(today) > 4 else "") + ".")
            elif any("timetable" in e for e in errors):
                parts.append("I can't reach your timetable.")
            else:
                parts.append("Nothing on your timetable today.")
            if any("Moodle" in e for e in errors):
                parts.append("I can't see your deadlines, because Moodle is refusing the link.")
            for e in due[:2]:
                days = (e["start"].date() - now.date()).days
                when = "today" if days == 0 else "tomorrow" if days == 1 else f"on {e['start']:%A}"
                title = e["title"].removesuffix(" is due").strip()
                parts.append(f"{title} is due {when}" + ("" if e["all_day"] else f" at {_at(e['start'])}") + ".")
    except Exception as e:
        config.log(f"[briefing] calendar: {type(e).__name__}: {e}")
    from . import timers
    today = [t for _, t in timers.running() if t.get("label") and datetime.fromtimestamp(t["end"]).date() == now.date()]
    if today:
        parts.append("Reminders: " + _join([f"{t['label']} at {_at(datetime.fromtimestamp(t['end']))}" for t in today[:3]]) + ".")
    return " ".join(parts)


@skill(r"(?:brief me|(?:give me )?(?:my |the )?(?:morning |daily )?briefing|what(?:'s| does) my day look(?:ing)? like(?: today)?|"
       r"what(?:'s| have i got| do i have) (?:on )?today|good morning(?: iris)?,? what(?:'s| have i got) (?:on )?today)")
def briefing(m, remote):
    return build()
