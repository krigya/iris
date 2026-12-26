"""'Remind me to call mum at 6', 'what are my reminders', 'cancel the reminder about mum'. Kept with the timers, so they
survive a restart and ring the same way."""
import re
import time
from datetime import datetime, timedelta

from . import skill, timers
from .clock import spoken_time

_DAYS = "monday tuesday wednesday thursday friday saturday sunday".split()
_CLOCK = r"(?:at |by )?(?:(?:half past|quarter past|quarter to) (?:\d{1,2}|[a-z]+)|\d{1,2}(?:[:.]\d\d)?(?: ?(?:am|pm))?|noon|midday|midnight|" \
         r"(?:one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve)(?: ?(?:am|pm|o'clock))?)"
_DAY = r"(?:today|tonight|tomorrow(?: morning| afternoon| evening| night)?|this (?:morning|afternoon|evening)|(?:on |next )?(?:" + "|".join(_DAYS) + "))"
WHEN = rf"(?:in {timers.DURATION}|{_DAY}(?: {_CLOCK})?|(?:at |by ){_CLOCK[len('(?:at |by )?'):]}(?: {_DAY})?)"
_NUMS = {w: i + 1 for i, w in enumerate("one two three four five six seven eight nine ten eleven twelve".split())}


def _number(w: str) -> int:
    return int(w) if w.isdigit() else _NUMS[w]


def parse_when(text: str, now: datetime | None = None) -> datetime | None:
    now = now or datetime.now()
    t = text.lower().strip()
    if t.startswith("in "):
        secs = timers.parse_duration(t[3:])
        return now + timedelta(seconds=secs) if secs else None
    day, part = None, None
    if m := re.search(_DAY, t):
        word = m[0].removeprefix("on ").removeprefix("next ")
        t = (t[:m.start()] + " " + t[m.end():]).strip()
        part = next((p for p in ("morning", "afternoon", "evening", "night") if p in word), None)
        if word.startswith("tomorrow"):
            day = 1
        elif word in _DAYS:
            day = (_DAYS.index(word) - now.weekday()) % 7 or 7
        else:
            day = 0
    t = re.sub(r"^(?:at|by) ", "", t).strip()
    ampm = "pm" if part in ("afternoon", "evening", "night") else "am" if part == "morning" else None
    if not t:
        if day is None:
            return None
        h, mins = {"afternoon": 14, "evening": 18, "night": 20}.get(part, 9), 0
        ampm = "set"
    elif t in ("noon", "midday"):
        h, mins, ampm = 12, 0, "set"
    elif t == "midnight":
        h, mins, ampm, day = 0, 0, "set", (day or 0) + 1
    elif m := re.fullmatch(r"(half past|quarter past|quarter to) (\w+)", t):
        try:
            h, mins = _number(m[2]), {"half past": 30, "quarter past": 15, "quarter to": -15}[m[1]]
        except KeyError:
            return None
    elif m := re.fullmatch(r"(\w+?)(?:[:.](\d\d))?(?: ?(am|pm|o'clock))?", t):
        try:
            h, mins = _number(m[1]), int(m[2] or 0)
        except KeyError:
            return None
        ampm = m[3] if m[3] in ("am", "pm") else ampm
    else:
        return None
    if h > 23 or mins > 59:
        return None
    if ampm == "pm" and h < 12:
        h += 12
    elif ampm == "am" and h == 12:
        h = 0
    base = now.replace(hour=0, minute=0, second=0, microsecond=0) + timedelta(days=day or 0)
    when = base + timedelta(hours=h, minutes=mins)
    if ampm is None and h <= 12:                              # "at 6": the next 6 o'clock when people are awake
        options = [base + timedelta(hours=x, minutes=mins) for x in (h % 12, h % 12 + 12)]
        good = [o for o in options if o > now and o.hour >= 7]
        when = good[0] if good else options[0] + timedelta(days=1 if h % 12 >= 7 else 1, hours=0 if h % 12 >= 7 else 12)
    if when <= now:
        when += timedelta(days=7 if text.split()[-1] in _DAYS else 1)
    return when


def say_when(when: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now()
    days = (when.date() - now.date()).days
    part = "in the morning" if when.hour < 12 else "in the afternoon" if when.hour < 18 else "this evening" if days == 0 else "in the evening"
    if (when - now).total_seconds() < 3600 and days == 0:
        return f"at {spoken_time(when)}"
    return f"{'tomorrow ' if days == 1 else f'on {when:%A} ' if days > 1 else ''}at {spoken_time(when)} {part}"


def _yours(what: str) -> str:
    """'call my mum' -> 'call your mum', so it reads right when she says it."""
    return re.sub(r"\b(my|me|i'm|i|mine)\b", lambda m: {"my": "your", "me": "you", "i'm": "you're", "i": "you", "mine": "yours"}[m[1].lower()],
                  what, flags=re.IGNORECASE)


@skill(rf"(?:set (?:a |me a )?reminder|remind me)(?: (?P<w1>{WHEN}))?(?:,? (?:to|that|about|for) )(?P<what>.+?)(?: (?P<w2>{WHEN}))?")
def remind(m, remote):
    from . import original
    when_text = m["w1"] or m["w2"]
    what = _yours(original(m["what"])).strip(" ,.")
    if not when_text:
        return f"When should I remind you to {what}? Say it with a time, like: remind me to {what} at six."
    when = parse_when(when_text)
    if not when:
        return None
    secs = (when - datetime.now()).total_seconds()
    if secs > 30 * 86400:
        return "I can only do reminders up to 30 days ahead."
    tid = timers.start(max(1, round(secs)), label=what)
    from .undo import can_undo
    can_undo(f"the reminder to {what} is cancelled", lambda: timers.cancel(tid))
    return f"I'll remind you {say_when(when)}: {what}."


@skill(r"(?:what(?:'s| are)|list|show(?: me)?|check|do i have any) (?:my |all my |the )?reminders?(?: do i have| set)?|what reminders (?:do i have|have i got)")
def list_reminders(m, remote):
    rs = [t for _, t in timers.running() if t.get("label")]
    if not rs:
        return "You don't have any reminders."
    return "; ".join(f"{t['label']} {say_when(datetime.fromtimestamp(t['end']))}" for t in rs[:6]).capitalize() + "."


@skill(r"(?:cancel|delete|remove|clear) (?:the |my |that |all my |all the )?reminders?(?: (?:about|to|for) (?P<what>.+))?")
def cancel_reminder(m, remote):
    rs = [(tid, t) for tid, t in timers.running() if t.get("label")]
    if m["what"]:
        want = set(m["what"].split())
        rs = [(tid, t) for tid, t in rs if want & set(t["label"].lower().split())]
    if not rs:
        return "I can't find a reminder like that." if m["what"] else "You don't have any reminders."
    if len(rs) > 1 and "all" not in m.group(0) and "reminders" not in m.group(0):
        return "You've got a few: " + "; ".join(t["label"] for _, t in rs[:5]) + ". Which one?"
    for tid, _ in rs:
        timers.cancel(tid)
    return "Reminder cancelled." if len(rs) == 1 else f"Cancelled {len(rs)} reminders."


@skill(rf"(?:no,? |actually,? |wait,? )*(?:make|change|set) (?:it|that|the timer)(?: to| for)? (?P<n>{timers._NUM})(?: ?(?P<unit>{timers._UNIT}))?(?: instead)?")
def change_timer(m, remote):
    """'Actually make it 30', just after setting a timer."""
    from . import last
    if last["name"] not in ("set_timer", "change_timer") or time.time() - last["time"] > 180:
        return None
    ts = [(tid, t) for tid, t in timers.running() if not t.get("label")]
    if not ts:
        return None
    tid, old = max(ts, key=lambda x: x[0])                    # the newest one
    unit = timers._UNITS[m["unit"]] if m["unit"] else 60 if old["seconds"] % 60 == 0 else 1
    secs = round(timers._num(m["n"]) * unit)
    if not 0 < secs <= timers.MAX_SECONDS:
        return None
    timers.cancel(tid)
    timers.start(secs)
    return f"Changed it to {timers.say_duration(secs)}."
