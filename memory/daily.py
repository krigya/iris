"""Conversation log + daily diary.
Every exchange is logged to memory/conversations/<date>.jsonl. Once a day, Iris writes herself a short
summary of each past day (what he worked on, what they talked about) into memory/daily/<date>.md,
and the last few summaries go into her instructions."""
import json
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


def write_summary(client, model: str, day: str, extra: dict) -> bool:
    start = datetime.strptime(day, "%Y-%m-%d")
    act = activity.summary(start, start + timedelta(days=1), max_lines=40)
    conv = _conversation_text(day)
    if "nothing recorded" in act and not conv:
        return False
    prompt = (f"Write Iris's private diary entry for {start:%A %d %B %Y} about Agastya, from the data below.\n"
              "4-7 short bullet points: what he worked on (courses, projects, files), roughly how long, "
              "anything he asked to remember or plans he mentioned, and how much gaming. Facts only, no fluff.\n\n"
              f"<activity>\n{act}\n</activity>\n\n<conversations>\n{conv or '(none)'}\n</conversations>")
    resp = client.messages.create(model=model, max_tokens=400, **extra,
                                  messages=[{"role": "user", "content": prompt}])
    text = "".join(b.text for b in resp.content if b.type == "text").strip()
    if text:
        DAILY_DIR.mkdir(exist_ok=True)
        (DAILY_DIR / f"{day}.md").write_text(f"# {start:%A %d %B %Y}\n{text}\n", encoding="utf-8")
        print(f"[daily] wrote diary for {day}")
    return bool(text)


def start_diary_writer(client, model: str, extra: dict):
    """In the background: write diaries for any of the last 7 days that don't have one yet."""
    def run():
        time.sleep(30)                                  # let startup finish first
        for back in range(7, 0, -1):
            day = f"{datetime.now() - timedelta(days=back):%Y-%m-%d}"
            if not (DAILY_DIR / f"{day}.md").exists():
                try:
                    write_summary(client, model, day, extra)
                except Exception as e:
                    print(f"[daily] couldn't summarise {day}: {e}")
    threading.Thread(target=run, daemon=True).start()


def recent_summaries(n: int = KEEP_DAYS_IN_PROMPT) -> str:
    if not DAILY_DIR.exists():
        return ""
    files = sorted(DAILY_DIR.glob("*.md"))[-n:]
    return "\n\n".join(f.read_text(encoding="utf-8").strip() for f in files)
