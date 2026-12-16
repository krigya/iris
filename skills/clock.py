"""Time and date, said the way a person would say them (no brain needed)."""
from datetime import datetime

from num2words import num2words

from . import skill

_HOUR_WORDS = [num2words(h) for h in range(13)]


def spoken_time(now: datetime) -> str:
    """10:15 -> 'quarter past ten', 14:30 -> 'half past two', 9:45 -> 'quarter to ten', 10:17 -> 'ten seventeen'."""
    h, m = now.hour % 12 or 12, now.minute
    nxt = h % 12 + 1
    if m == 0:
        return f"{_HOUR_WORDS[h]} o'clock"
    if m == 15:
        return f"quarter past {_HOUR_WORDS[h]}"
    if m == 30:
        return f"half past {_HOUR_WORDS[h]}"
    if m == 45:
        return f"quarter to {_HOUR_WORDS[nxt]}"
    if m % 5 == 0:
        return f"{num2words(m)} past {_HOUR_WORDS[h]}" if m < 30 else f"{num2words(60 - m)} to {_HOUR_WORDS[nxt]}"
    return f"{_HOUR_WORDS[h]} {'oh ' if m < 10 else ''}{num2words(m)}"


def _part_of_day(now: datetime) -> str:
    h = now.hour
    if h < 5 or h >= 22:
        return "at night"
    if h < 12:
        return "in the morning"
    if h < 18:
        return "in the afternoon"
    return "in the evening"


def spoken_date(now: datetime, year: bool = False) -> str:
    d = f"{now:%A} the {num2words(now.day, to='ordinal')} of {now:%B}"
    return d + (f", {now.year}" if year else "")


_NOW = r"(?: (?:now|right now|today|at the moment|currently))?"


@skill(r"(?:what(?:'s| is) the time|what time is it|what time it is|what time(?:'s| is) it|whats the time|"
       r"(?:the )?time|got the time|do you (?:know|have) the time|time check)" + _NOW)
def time_now(m, remote):
    now = datetime.now()
    return f"It's {spoken_time(now)} {_part_of_day(now)}."


@skill(r"(?:what(?:'s| is) (?:the|today's) date|what date is it|(?:today's|the) date|"
       r"what day is (?:it|today)|which day is (?:it|today)|what(?:'s| is) today|what day of the week is it)" + _NOW)
def date_today(m, remote):
    return f"It's {spoken_date(datetime.now())}."


@skill(r"(?:what year is it|what(?:'s| is) the year)" + _NOW)
def year_now(m, remote):
    return f"It's {datetime.now().year}."
