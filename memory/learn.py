"""Learns about him from what he says. When a chat goes quiet, the model suggests things worth keeping, and code
checks each one against his exact words before it's saved. What SHE said is never used: she can be wrong."""
import json
import re
import threading
import time
from datetime import datetime, timedelta

import config
import models
from . import daily, store

QUIET = 90                            # seconds after his last message
CURSOR = config.MEMORY_DIR / "learned.json"
_last_turn = 0.0
_new = threading.Event()

PROMPT = """Below are messages Agastya sent to his assistant. Pick out only things worth remembering for months:
who he is, his goals and plans, people in his life, what he likes, his projects, and important events.

Most messages contain NOTHING worth keeping. Skip questions, commands, small talk, complaints about the assistant,
and anything only true right now. Never guess or add detail.

For each one write a line with exactly three parts:
kind | the fact, as a short sentence about him | the exact words he used, copied from the message
kind is one of: about, goal, person, likes, project, event
If there is nothing, write only: NONE

Examples:
Message: my exam for quantum is on 14 jan and im kinda stressed
event | His quantum exam is on 14 January | my exam for quantum is on 14 jan
Message: open youtube
NONE
Message: how long did i play rocket league
NONE

Messages:
"""
_ASKING = re.compile(r"^(?:(?:hey|hi|ok|okay|so|and|iris|please|wait)[\s,]+)*(?:can|could|would|will|open|play|set|put|turn|stop|"
                     r"close|type|write|press|show|check|look|search|find|what|whats|what's|how|when|where|who|why|which|is|are|"
                     r"do|does|did|tell|give|make|solve|explain|go)\b", re.IGNORECASE)


def turn_happened():
    global _last_turn
    _last_turn = time.time()
    _new.set()


def _simple(t: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", t.lower().replace("'", "").replace("’", "")))


def worth_reading(message: str) -> bool:
    """Could this contain a fact about him? Commands and questions can't, unless he also says something about himself."""
    m = message.strip()
    about_him = re.search(r"\b(i'?m|i am|i|my|me|we|our)\b", m, re.IGNORECASE)
    if len(m.split()) < 4 or not about_him:
        return False
    return not (_ASKING.match(m) and len(m.split()) < 14) and not m.endswith("?")


def check(suggestions: str, messages: list[str]) -> list[tuple[str, str]]:
    """Keep only suggestions whose quote he really typed or said, and whose fact is made of those words."""
    said, out = [_simple(m) for m in messages], []
    for line in suggestions.splitlines():
        parts = [p.strip(" -*\"“”'") for p in line.split("|")]
        if len(parts) != 3 or parts[0].lower() not in store.KINDS:
            continue
        kind, fact, quote = parts[0].lower(), parts[1], _simple(parts[2])
        source = next((s for s in said if quote and quote in s), None)
        if not source or len(quote.split()) < 3:
            config.log(f"[memory] rejected, not his words: {line[:120]!r}")
            continue
        new = store.words(fact) - store.words(source)
        numbers = set(re.findall(r"\d+", fact)) - set(re.findall(r"\d+", source))
        if numbers or len(new) > max(1, len(store.words(fact)) * .34):
            config.log(f"[memory] rejected, adds detail: {line[:120]!r}")
            continue
        out.append((kind, fact))
    return out


def learn_from(messages: list[str], ask) -> list[tuple[str, str]]:
    messages = [m for m in messages if worth_reading(m)]
    out = []
    for i in range(0, len(messages), 8):                   # small batches: a small model loses track of long lists
        batch = messages[i:i + 8]
        out += check(ask(PROMPT + "\n".join(f"Message: {m[:400]}" for m in batch)), batch)
    return out


def _ask(prompt: str) -> str:
    s = models.slot("fast")
    r = s.client.messages.create(**{**s.params(), "max_tokens": 400}, messages=[{"role": "user", "content": prompt}])
    return "".join(b.text for b in r.content if b.type == "text")


def catch_up() -> int:
    """Read everything he's said since last time. Returns how many new things she learned."""
    try:
        done = json.loads(CURSOR.read_text(encoding="utf-8"))
    except (OSError, ValueError):                          # first run: start from now, not from months of old chat
        done = {f.stem: len(f.read_text(encoding="utf-8").splitlines()) for f in daily.CONV_DIR.glob("*.jsonl")} \
            if daily.CONV_DIR.exists() else {}
        CURSOR.write_text(json.dumps(done), encoding="utf-8")
    learned = 0
    for f in sorted(daily.CONV_DIR.glob("*.jsonl")) if daily.CONV_DIR.exists() else ():
        lines = f.read_text(encoding="utf-8").splitlines()
        new = lines[done.get(f.stem, 0):]
        if not new:
            continue
        said = []
        for ln in new:
            try:
                said.append(json.loads(ln)["you"])
            except (ValueError, KeyError):
                pass
        for kind, fact in learn_from(said, _ask):
            learned += store.add(fact, kind, "told", f.stem)
        done[f.stem] = len(lines)
        CURSOR.write_text(json.dumps(done), encoding="utf-8")
    return learned


def habits(days: int = 14) -> list[str]:
    """What the activity log shows about him. Worked out by code, so nothing can be made up."""
    from . import activity
    end = datetime.now()
    total, seen = activity.totals(end - timedelta(days=days), end)
    if seen < 3:
        return []
    top = [(a, m) for a, m in total if m / seen >= 20 and a not in ("idle", "Terminal", "File Explorer")][:4]
    if not top:
        return []
    return ["On days the PC is recorded he spends about " +
            ", ".join(f"{activity._fmt(m * 60 / seen)} on {a}" for a, m in top)]


def start():
    def run():
        time.sleep(45)
        while True:
            try:
                catch_up()
            except Exception as e:
                config.log(f"[memory] couldn't learn from the chat: {type(e).__name__}: {e}")
            _new.wait()
            _new.clear()
            from brain import gpu
            while time.time() - _last_turn < QUIET or gpu.released:      # never compete with a conversation or a game
                time.sleep(5)
    threading.Thread(target=run, daemon=True, name="iris-learn").start()
