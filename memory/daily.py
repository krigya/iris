"""Conversation log + daily diary.
Every exchange is logged to memory/conversations/<date>.jsonl. Once a day, Iris writes herself a short
summary of each past day (what he worked on, what they talked about) into memory/daily/<date>.md,
and the last few summaries go into her instructions."""
import json
import re
import threading
import time
from datetime import datetime, timedelta

import config
from . import activity

CONV_DIR = config.MEMORY_DIR / "conversations"
DAILY_DIR = config.MEMORY_DIR / "daily"
KEEP_DAYS_IN_PROMPT = 3


def log_turn(user: str, reply: str):
    CONV_DIR.mkdir(exist_ok=True)
    path = CONV_DIR / f"{datetime.now():%Y-%m-%d}.jsonl"
    with open(path, "a", encoding="utf-8") as f:
        f.write(json.dumps({"t": f"{datetime.now():%H:%M}", "you": user, "iris": reply}) + "\n")
    from . import learn
    learn.turn_happened()


def _conversation_text(day: str, limit: int = 5000) -> str:
    path = CONV_DIR / f"{day}.jsonl"
    if not path.exists():
        return ""
    lines = []
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            d = json.loads(line)
            lines.append(f"{d['t']} Agastya: {d['you']}\n      Iris: {d['iris'][:300]}")
        except Exception:
            continue
    text = "\n".join(lines)
    return text[-limit:]


ENOUGH_MINUTES = 20            # less than this and no chat: too little for the model, which fills gaps with inventions


def _simple(text: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", text.lower()))


def only_true(entry: str, source: str) -> str:
    """Drop any line that names something ("Project Phoenix") which isn't in that day's data."""
    source, kept = _simple(source), []
    for line in entry.splitlines():
        names = re.findall(r"[\"“]([^\"”]{3,})[\"”]", line)
        if all(_simple(n) in source for n in names):
            kept.append(line)
        else:
            config.log(f"[daily] dropped a line with no evidence: {line.strip()[:120]!r}")
    return "\n".join(kept).strip()


def _quiet_day(act: str) -> str:
    apps = re.search(r"^Time by app: (.*)$", act, re.MULTILINE)
    return f"- Hardly used the PC. Recorded: {apps[1] if apps else 'almost nothing'}."


def write_summary(slot, day: str) -> bool:
    start = datetime.strptime(day, "%Y-%m-%d")
    act = activity.summary(start, start + timedelta(days=1), max_lines=40)
    conv = _conversation_text(day)
    if "nothing recorded" in act and not conv:
        return False
    if not conv and activity.minutes(start, start + timedelta(days=1)) < ENOUGH_MINUTES:
        return _save_entry(start, _quiet_day(act))          # written by code: nothing to make up
    prompt = (f"Write Iris's private diary entry for {start:%A %d %B %Y} about Agastya, from the data below.\n"
              "4-7 short bullet points: what he worked on (courses, projects, files), roughly how long, "
              "anything he asked to remember or plans he mentioned, and how much gaming. Facts only, no fluff. "
              "Use ONLY what is in the data. If something isn't there, leave it out; never fill a gap or guess.\n\n"
              f"<activity>\n{act}\n</activity>\n\n<conversations>\n{conv or '(none)'}\n</conversations>")
    resp = slot.client.messages.create(
        **slot.params(), messages=[{"role": "user", "content": prompt}])
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    return _save_entry(start, only_true(text, f"{act}\n{conv}") or (_quiet_day(act) if text else ""))


def _save_entry(start: datetime, text: str) -> bool:
    if text:
        DAILY_DIR.mkdir(exist_ok=True)
        (DAILY_DIR / f"{start:%Y-%m-%d}.md").write_text(f"# {start:%A %d %B %Y}\n{text}\n", encoding="utf-8")
        print(f"[daily] wrote diary for {start:%Y-%m-%d}")
    return bool(text)


def start_diary_writer(slot):
    """In the background: write diaries for any of the last 7 days that don't have one yet."""
    def run():
        time.sleep(30)                                  # let startup finish first
        for back in range(7, 0, -1):
            day = f"{datetime.now() - timedelta(days=back):%Y-%m-%d}"
            if not (DAILY_DIR / f"{day}.md").exists():
                try:
                    write_summary(slot, day)
                except Exception as e:
                    print(f"[daily] couldn't summarise {day}: {e}")
    threading.Thread(target=run, daemon=True).start()


def recent_summaries(n: int = KEEP_DAYS_IN_PROMPT) -> str:
    """Only the last few days by date. An old entry isn't "recent" just because nothing came after it."""
    if not DAILY_DIR.exists():
        return ""
    since = f"{datetime.now() - timedelta(days=n):%Y-%m-%d}"
    files = [f for f in sorted(DAILY_DIR.glob("*.md")) if f.stem >= since]
    return "\n\n".join(f.read_text(encoding="utf-8").strip() for f in files)
