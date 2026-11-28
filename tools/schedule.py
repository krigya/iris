"""Schedule, deadlines and email tools (read-only)."""
from datetime import datetime, timedelta

from integrations import calendars
from . import tool


def _day_start(day: str) -> datetime:
    today = datetime.now().replace(hour=0, minute=0, second=0, microsecond=0)
    d = (day or "today").strip().lower()
    if d == "today":
        return today
    if d == "tomorrow":
        return today + timedelta(days=1)
    if d == "yesterday":
        return today - timedelta(days=1)
    days = ["monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday"]
    if d in days:                                       # next occurrence of that weekday
        return today + timedelta(days=(days.index(d) - today.weekday()) % 7)
    return datetime.strptime(d, "%Y-%m-%d")


@tool(
    "get_schedule",
    "Agastya's schedule: lectures/labs from his UCL timetable, Moodle events and Google Calendar. "
    "Use for 'what's on tomorrow', 'when's my next lecture', 'am I free on Friday'.",
    {
        "day": {"type": "string", "description": "'today', 'tomorrow', a weekday name, or YYYY-MM-DD."},
        "days": {"type": "integer", "description": "How many days to cover (default 1, max 14)."},
    },
)
def get_schedule(day: str = "today", days: int = 1):
    if not calendars.connected_sources():
        return "No calendars connected yet (add IRIS_TIMETABLE_ICS / IRIS_MOODLE_ICS to .env)."
    start = _day_start(day)
    events, errors = calendars.events_between(start, start + timedelta(days=min(max(days, 1), 14)))
    lines = [calendars.fmt(e, with_day=days > 1) for e in events] or ["Nothing scheduled."]
    if errors:
        lines.append(f"(couldn't reach: {', '.join(errors)})")
    return "\n".join(lines)


@tool(
    "upcoming_deadlines",
    "Upcoming coursework deadlines and due dates (from Moodle and calendars). "
    "Use for 'what's due this week', 'any deadlines coming up', 'when is X due'.",
    {"days": {"type": "integer", "description": "How many days ahead to look (default 14)."}},
)
def upcoming_deadlines(days: int = 14):
    now = datetime.now()
    events, errors = calendars.events_between(now, now + timedelta(days=days))
    due = [calendars.fmt(e, with_day=True) for e in events if calendars.is_deadline(e)]
    out = "\n".join(due) or f"No deadlines in the next {days} days."
    return out + (f"\n(couldn't reach: {', '.join(errors)})" if errors else "")


@tool(
    "check_email",
    "Search Agastya's Gmail (read-only). Uses Gmail search syntax, e.g. 'is:unread', "
    "'from:ucl.ac.uk newer_than:3d', 'subject:interview'. Returns sender, subject, date and a preview.",
    {
        "query": {"type": "string", "description": "Gmail search query (default 'is:unread in:inbox')."},
        "max_results": {"type": "integer", "description": "How many (default 5)."},
    },
)
def check_email(query: str = "is:unread in:inbox", max_results: int = 5):
    from integrations import google
    if not google.connected():
        return "Gmail isn't connected yet (run: python -m integrations.google)."
    mails = google.search_mail(query or "is:unread in:inbox", min(max_results, 10))
    return mails or "No emails match."


@tool(
    "read_email",
    "Read the full text of one email, using the id from check_email.",
    {"id": {"type": "string", "description": "Email id from check_email."}},
    ["id"],
)
def read_email(id: str):
    from integrations import google
    return google.read_mail(id)
