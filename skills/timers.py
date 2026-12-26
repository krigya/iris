"""Simple countdown timers: set, check, cancel. Saved to memory/timers.json so they survive a restart.

When one finishes, `on_ring(text)` is called (the voice loop sets it to speak; the default beeps and logs)
and `notify_phone(text)` sends it to Telegram on a background thread, so ringing is never delayed.
Timers that finished while Iris was off are announced on the next start if they're recent (MISSED_GRACE),
otherwise just dropped."""
import json
import os
import re
import sys
import threading
import time
from datetime import datetime

import config
from integrations import notify
from . import skill
from .clock import spoken_time

_NUM_WORDS = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen "
    "seventeen eighteen nineteen".split())}
_NUM_WORDS.update({"twenty": 20, "thirty": 30, "forty": 40, "fifty": 50, "sixty": 60, "ninety": 90,
                   "a": 1, "an": 1, "one hundred": 100, "a hundred": 100})
_UNITS = {"h": 3600, "hr": 3600, "hrs": 3600, "hour": 3600, "hours": 3600,
          "m": 60, "min": 60, "mins": 60, "minute": 60, "minutes": 60,
          "s": 1, "sec": 1, "secs": 1, "second": 1, "seconds": 1}
_NUM = r"(?:\d+(?:\.\d+)?|(?:twenty|thirty|forty|fifty)(?:[\s-](?:one|two|three|four|five|six|seven|eight|nine))?|" \
       r"(?:a |one )?hundred|zero|one|two|three|four|five|six|seven|eight|nine|ten|eleven|twelve|thirteen|" \
       r"fourteen|fifteen|sixteen|seventeen|eighteen|nineteen|sixty|ninety|an?)"
_UNIT = r"(?:hours?|hrs?|h|minutes?|mins?|m|seconds?|secs?|s)"
_PART = re.compile(rf"({_NUM})(?:\s+and\s+a\s+half|\s*½)?[\s-]*({_UNIT})\b(?:\s+and\s+a\s+half)?")
DURATION = rf"(?:(?:half an hour|half a minute|(?:a )?quarter of an hour)|(?:{_NUM}(?:\s+and\s+a\s+half)?[\s-]*" \
           rf"{_UNIT}(?:\s+and\s+a\s+half)?(?:,?\s*(?:and\s+)?{_NUM}[\s-]*{_UNIT})*))"


def _num(word: str) -> float:
    word = word.strip().replace("-", " ")
    try:
        return float(word)
    except ValueError:
        pass
    if word in _NUM_WORDS:
        return _NUM_WORDS[word]
    tens, _, ones = word.partition(" ")
    return _NUM_WORDS[tens] + _NUM_WORDS.get(ones, 0)


def parse_duration(text: str) -> int | None:
    """'5 minutes' -> 300, 'an hour and a half' -> 5400, '1 hour 30 mins' -> 5400, 'half an hour' -> 1800."""
    t = text.lower().strip()
    fixed = {"half an hour": 1800, "half a minute": 30, "a quarter of an hour": 900, "quarter of an hour": 900}
    if t in fixed:
        return fixed[t]
    total, found = 0.0, False
    for m in _PART.finditer(t):
        n = _num(m.group(1))
        if "half" in m.group(0) or "½" in m.group(0):
            n += 0.5
        total += n * _UNITS[m.group(2)]
        found = True
    return int(round(total)) if found and total > 0 else None


def say_duration(seconds: int) -> str:
    """5400 -> '1 hour 30 minutes', 90 -> '1 minute 30 seconds'."""
    h, rest = divmod(int(seconds), 3600)
    m, s = divmod(rest, 60)
    parts = [f"{v} {name}{'' if v == 1 else 's'}" for v, name in ((h, "hour"), (m, "minute"), (s, "second")) if v]
    return " ".join(parts) or "0 seconds"


def _label(seconds: int) -> str:
    """Name a timer like people do: '5 minute', '1 hour 30 minute'."""
    return re.sub(r"s\b", "", say_duration(seconds))


# ---------------------------------------------------------------- the timers themselves
_lock = threading.Lock()
_timers: dict[int, dict] = {}            # id -> {"seconds", "end", "thread"}
_next_id = 1
_loaded = False
MAX_SECONDS = 24 * 3600
MISSED_REMINDER = 7 * 24 * 3600          # a missed reminder still matters days later
MISSED_GRACE = 6 * 3600                  # announce timers that ended while Iris was off, if this recent
STORE = config.MEMORY_DIR / "timers.json"
PHONE = os.getenv("IRIS_TIMER_TELEGRAM", "1") != "0"


def _beep():
    if sys.platform == "win32":
        import winsound
        for _ in range(3):
            winsound.Beep(880, 180)
            time.sleep(0.12)


def _default_ring(text: str):
    config.log(f"[timer] {text}")
    _beep()


on_ring = _default_ring                  # replaced by the voice loop so she says it out loud
notify_phone = notify.telegram           # replaced in tests


def _save():
    """Write the pending timers to disk (call with _lock held). Atomic, so a crash can't leave half a file."""
    data = {"next_id": _next_id,
            "timers": [{"id": tid, "seconds": t["seconds"], "end": t["end"], "label": t.get("label")} for tid, t in _timers.items()]}
    try:
        STORE.parent.mkdir(parents=True, exist_ok=True)
        tmp = STORE.with_name(STORE.name + ".tmp")
        tmp.write_text(json.dumps(data, indent=1), encoding="utf-8")
        os.replace(tmp, STORE)
    except Exception as e:
        config.log(f"[timer] couldn't save timers: {e}")


def _announce(text: str):
    if PHONE:
        threading.Thread(target=_phone, args=(text,), daemon=True).start()
    try:
        on_ring(text)
    except Exception as e:
        config.log(f"[timer] ring failed: {e}")
        _beep()


def _phone(text: str):
    try:
        notify_phone(text)
    except Exception as e:
        config.log(f"[timer] Telegram ring failed: {type(e).__name__}: {e}")


def _ring(tid: int):
    with _lock:
        t = _timers.pop(tid, None)
        if t:
            _save()
    if t:
        _announce(f"Agastya, reminder: {t['label']}." if t.get("label") else
                  f"Agastya, your {_label(t['seconds'])} timer is done.")


def _schedule(tid: int, seconds: int, end: float, label: str | None = None):
    """Add a timer (call with _lock held). Returns the thread; the caller starts it after releasing the lock."""
    th = threading.Timer(max(0.0, end - time.time()), _ring, args=(tid,))
    th.daemon = True
    _timers[tid] = {"seconds": seconds, "end": end, "thread": th, "label": label}
    return th


def restore() -> int:
    """Load saved timers once: restart the pending ones, announce recently missed ones. Returns how many restarted.
    Called by the voice loop at startup (after on_ring is set) and lazily by everything else, so a fresh
    timer never overwrites saved ones."""
    global _next_id, _loaded
    with _lock:
        if _loaded:
            return 0
        _loaded = True
        try:
            data = json.loads(STORE.read_text(encoding="utf-8"))
        except FileNotFoundError:
            return 0
        except Exception as e:
            config.log(f"[timer] couldn't read {STORE.name}, ignoring it: {e}")
            return 0
        now, threads, missed = time.time(), [], []
        for t in data.get("timers", []):
            try:
                tid, seconds, end = int(t["id"]), int(t["seconds"]), float(t["end"])
            except (KeyError, TypeError, ValueError):
                continue
            if tid in _timers:
                continue
            if end > now:
                threads.append(_schedule(tid, seconds, end, t.get("label")))
            elif now - end <= (MISSED_REMINDER if t.get("label") else MISSED_GRACE):
                missed.append((seconds, end, t.get("label")))
            else:
                config.log(f"[timer] dropped a {_label(seconds)} timer that ended at {datetime.fromtimestamp(end)}")
        ids = [int(t.get("id", 0)) for t in data.get("timers", []) if str(t.get("id", "")).isdigit()]
        _next_id = max([_next_id, int(data.get("next_id", 1) or 1)] + [i + 1 for i in ids])
        _save()
    for th in threads:
        th.start()
    if threads:
        config.log(f"[timer] restored {len(threads)} timer(s)")
    for seconds, end, label in sorted(missed, key=lambda x: x[1]):
        when = datetime.fromtimestamp(end)
        if label:
            day = "" if when.date() == datetime.now().date() else f" on {when:%A}"
            _announce(f"Agastya, while I was off you missed a reminder{day}: {label}.")
            continue
        _announce(f"Agastya, your {_label(seconds)} timer finished while I was off, at "
                  f"{spoken_time(datetime.fromtimestamp(end))}.")
    return len(threads)


def start(seconds: int, label: str | None = None) -> int:
    global _next_id
    restore()
    with _lock:
        tid, _next_id = _next_id, _next_id + 1
        th = _schedule(tid, seconds, time.time() + seconds, label)
        _save()
    th.start()
    return tid


def cancel(tid: int):
    restore()
    with _lock:
        t = _timers.pop(tid, None)
        if t:
            _save()
    if t:
        t["thread"].cancel()


def running() -> list[tuple[int, dict]]:
    restore()
    with _lock:
        return sorted(_timers.items(), key=lambda kv: kv[1]["end"])


# ---------------------------------------------------------------- skills
_T = r"(?:timer|countdown)"


@skill(rf"(?:(?:set|start|put|do|run|give|get|make|create|add|begin)(?: up| on)?(?: me)?|i need|i want)(?: a| an| another)?(?: new)? {_T}(?: on)? (?:for|of|on) (?P<d>{DURATION})|"
       rf"(?:(?:set|start|put|do|run|give|get|make|create|add|begin)(?: up| on)?(?: me)?|i need|i want)(?: a| an| another)? (?P<d2>{DURATION}) {_T}|"
       rf"(?:let me know|tell me|buzz me|ping me|alert me|nudge me|shout|give me a shout|wake me(?: up)?)(?: when| in| after)+ (?P<d5>{DURATION})"
       r"(?: (?:has|have) (?:passed|gone)| (?:is|are) up| from now| later)?|"
       rf".{{3,40}} (?:needs|takes|has) (?P<d6>{DURATION}),? (?:so )?time it|"
       rf"(?P<d3>{DURATION}) {_T}|(?:an? )?{_T} (?:for )?(?P<d4>{DURATION})")
def set_timer(m, remote):
    text = next(g for g in (m.group(k) for k in ("d", "d2", "d3", "d4", "d5", "d6")) if g)
    seconds = parse_duration(text)
    if not seconds:
        return None                                       # odd phrasing: let the brain deal with it
    if seconds > MAX_SECONDS:
        return "Timers max out at 24 hours for now."
    tid = start(seconds)
    from .undo import can_undo
    can_undo(f"your {_label(seconds)} timer is cancelled", lambda: cancel(tid))
    n = sum(not t.get("label") for _, t in running())
    extra = f" That's {n} running." if n > 1 else ""
    return f"Timer set for {say_duration(seconds)}.{extra}"


@skill(rf"(?:how (?:long|much time)(?: is| have i got| do i have)?(?: left| remaining)(?: on)?(?: the| my)?(?: {_T}s?)?|"
       rf"what(?:'s| is) left on (?:the |my )?{_T}|(?:any|what) {_T}s?(?: are| do i have)?(?: running| set| on)?|"
       rf"(?:check|list)(?: the| my)? {_T}s?|how(?:'s| is) (?:the |my )?{_T}(?: doing| going)?|"
       rf"(?:do i have|have i got) (?:a|any) {_T}s?(?: running| set| on)?)")
def timer_status(m, remote):
    ts = [x for x in running() if not x[1].get("label")]          # reminders have their own list
    if not ts:
        return "You don't have any timers running."
    now = time.time()
    lines = [f"{say_duration(max(1, round(t['end'] - now)))} left on your {_label(t['seconds'])} timer"
             for _, t in ts]
    if len(lines) == 1:
        return lines[0][0].upper() + lines[0][1:] + "."
    return f"You've got {len(lines)} timers. " + "; ".join(lines) + "."


@skill(rf"(?:cancel|stop|clear|delete|remove|kill|turn off|end)(?: the| my| that| all(?: the| my)?| both(?: the| my)?)?"
       rf"(?: (?P<d>{DURATION}))? {_T}s?")
def cancel_timer(m, remote):
    ts = [x for x in running() if not x[1].get("label")]
    if not ts:
        return "There aren't any timers running."
    if m.group("d"):
        want = parse_duration(m.group("d"))
        match = [tid for tid, t in ts if t["seconds"] == want]
        if not match:
            return f"I can't find a {_label(want)} timer."
        cancel(match[0])
        return f"Cancelled your {_label(want)} timer."
    for tid, _ in ts:
        cancel(tid)
    return "Timer cancelled." if len(ts) == 1 else f"Cancelled all {len(ts)} timers."
