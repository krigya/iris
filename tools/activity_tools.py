"""Tools for asking about past activity."""
from memory import activity
from . import tool


@tool(
    "what_was_i_doing",
    "Look up what Agastya was doing on his PC: which apps and windows (files, pages, games) and for how long. "
    "Use for 'what was I working on last night', 'how long did I play Valorant today', 'where did I leave off'. "
    "Last night = day 'yesterday' from_hour 18. This morning = 'today' to_hour 12. For 'recently' use last_hours.",
    {
        "day": {"type": "string", "description": "'today', 'yesterday', or a date like 2026-11-26."},
        "from_hour": {"type": "number", "description": "Start hour 0-24 (optional)."},
        "to_hour": {"type": "number", "description": "End hour 0-24 (optional)."},
        "last_hours": {"type": "number", "description": "Instead of a day: the last N hours."},
    },
)
def what_was_i_doing(day: str = "today", from_hour: float | None = None, to_hour: float | None = None,
                     last_hours: float | None = None):
    if last_hours:
        from datetime import datetime, timedelta
        end = datetime.now()
        return activity.summary(end - timedelta(hours=last_hours), end)
    start, end = activity.day_range(day, from_hour, to_hour)
    return activity.summary(start, end)
