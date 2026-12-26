"""'How long did I play Rocket League on the 25th?' answered straight from the activity log, so it's never a guess."""
import re
from datetime import datetime, timedelta

from . import skill

ALIASES = {"rl": "rocketleague", "rocket": "rocketleague", "r6": "rainbowsix", "siege": "rainbowsix",
           "rainbow six siege": "rainbowsix", "val": "valorant", "ow": "overwatch2", "overwatch": "overwatch2",
           "cs": "cs2", "csgo": "cs2", "google": "chrome", "google chrome": "chrome", "vscode": "vscode", "vs code": "vscode"}
_MONTHS = "jan feb mar apr may jun jul aug sep oct nov dec".split()
_DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_WHEN = (r"(?P<when>today|tonight|yesterday|last night|this week|last week|this month|(?:the )?(?:last|past) \d+ days|"
         r"(?:on )?(?:last )?(?:mon|tues|wednes|thurs|fri|satur|sun)day|"
         r"(?:on )?(?:the )?\d{1,2}(?:st|nd|rd|th)?(?: of)?(?: [a-z]{3,9})?(?: \d{4})?|(?:on )?christmas(?: day)?|"
         r"(?:on )?[a-z]{3,9} \d{1,2}(?:st|nd|rd|th)?(?:,? \d{4})?)")


def key(name: str) -> str:
    n = name.lower().strip()
    return ALIASES.get(n) or re.sub(r"[^a-z0-9]", "", n)


def parse_when(text: str | None, now: datetime | None = None):
    """(start, end, how to say it), or None if it isn't a day she understands."""
    now = now or datetime.now()
    mid = now.replace(hour=0, minute=0, second=0, microsecond=0)
    day = timedelta(days=1)
    t = re.sub(r"^(?:on )?(?:the )?", "", (text or "today").strip().lower())
    if t in ("today", "tonight"):
        return mid, now, "today"
    if t == "yesterday":
        return mid - day, mid, "yesterday"
    if t == "last night":
        return mid - timedelta(hours=6), mid + timedelta(hours=5), "last night"
    if t in ("this week", "last week"):
        monday = mid - timedelta(days=mid.weekday())
        return (monday, now, t) if t == "this week" else (monday - 7 * day, monday, t)
    if t == "this month":
        return mid.replace(day=1), now, t
    if m := re.fullmatch(r"(?:last|past) (\d+) days", t):
        return mid - int(m[1]) * day, now, f"in the last {m[1]} days"
    if m := re.fullmatch(r"(?:last )?(\w+day)", t):
        if m[1] in _DAYS:
            d = mid - timedelta(days=(mid.weekday() - _DAYS.index(m[1])) % 7 or 7)
            return d, d + day, f"on {m[1].capitalize()}"
    if t.startswith("christmas"):
        t = "25 dec"
    m = re.fullmatch(r"(\d{1,2})(?:st|nd|rd|th)?(?: of)?(?: ([a-z]+))?(?: (\d{4}))?", t) or None
    d, mon, year = (m[1], m[2], m[3]) if m else (None, None, None)
    if not m and (m := re.fullmatch(r"([a-z]+) (\d{1,2})(?:st|nd|rd|th)?(?:,? (\d{4}))?", t)):
        mon, d, year = m[1], m[2], m[3]
    if not d or (mon and mon[:3] not in _MONTHS):
        return None
    try:
        when = mid.replace(day=1, month=_MONTHS.index(mon[:3]) + 1 if mon else mid.month, year=int(year or mid.year)
                           ).replace(day=int(d))
        if when > now and not year:                         # "25th December" said in January means last year's
            when = when.replace(year=when.year - 1) if mon else (when.replace(day=1) - day).replace(day=int(d))
    except ValueError:
        return None
    return when, when + day, f"on {when.day} {when:%B}"


def _clock(t: float) -> str:
    return datetime.fromtimestamp(t).strftime("%I:%M %p").lstrip("0").lower().replace(" ", "")


def answer(app: str, when: str | None) -> str | None:
    from memory import activity
    from .timers import say_duration
    span = parse_when(when)
    if not span:
        return None
    start, end, said = span
    known = {key(a): a for a in activity.app_names()}
    k = key(app)
    name = known.get(k) or next((a for n, a in known.items() if len(k) > 3 and (n.startswith(k) or k.startswith(n))), None)
    if not name:
        return None                                        # not an app she's ever seen: leave it to the brain
    runs = activity.runs(name, start, end)
    if not runs:
        if not activity.recorded(start, end):
            return f"I don't know. Nothing was being recorded {said}, so I can't tell you."
        return f"None that I recorded {said}."
    secs = sum(b - a for a, b in runs)
    mins = max(1, round(secs / 60))
    total = say_duration(mins * 60)
    longest = [r for r in runs if r[1] - r[0] >= 300]
    times = ""
    if (end - start).total_seconds() <= 100000 and 0 < len(longest) <= 3:
        times = ", " + " and ".join(f"{_clock(a)} to {_clock(b)}" for a, b in longest)
    return f"{total} on {name} {said}{times}."


_APP = r"(?P<app>[a-z0-9!' ]{2,30}?)"


@skill(rf"(?:(?:check|see|say|know|work out|find out) )?how (?:long|much|many hours|much time)(?: time)?(?: did| have| had)? i(?:'ve| have| did)?"
       rf"(?: been)? ?(?:play(?:ed|es|ing)?|spen[dt](?:ing)?|us(?:e|ed|ing)|on|in)(?: time)?(?: on| in| playing| using)? {_APP}"
       rf"(?: for)?(?: {_WHEN})?(?: so far)?")
def app_time(m, remote):
    return answer(m["app"], m["when"])


@skill(rf"how (?:many hours|much time|much) (?:of |on )?{_APP} (?:did|have) i (?:rack(?:ed)? up|play(?:ed)?|do|done|get|got|put|spend|spent)(?: in)?(?: {_WHEN})?")
def hours_of(m, remote):
    return answer(m["app"], m["when"])


@skill(rf"(?:what(?:'s| is|'s been| was)) my {_APP} (?:time|playtime|hours)(?: {_WHEN})?")
def my_app_time(m, remote):
    return answer(m["app"], m["when"])


@skill(rf"(?:what(?:'s| is| was) my screen ?time|how (?:long|much time) (?:have i|did i) (?:been |spend )?on (?:my|the) (?:pc|computer|laptop)|"
       rf"what (?:apps )?(?:did i|have i) (?:spend|spent|spending) (?:my |the )?(?:most )?time on|show (?:me )?my app times?)(?: {_WHEN})?")
def screen_time(m, remote):
    from memory import activity
    from .timers import say_duration
    span = parse_when(m["when"])
    if not span:
        return None
    start, end, said = span
    total, _ = activity.totals(start, end)
    total = [(a, x) for a, x in total if a != "idle" and x >= 1]
    if not total:
        return f"I don't know. Nothing was recorded {said}."
    top = ", ".join(f"{a} {say_duration(round(x) * 60)}" for a, x in total[:5])
    return f"{say_duration(round(sum(x for _, x in total)) * 60)} {said}. Most of it: {top}."
