"""What Iris knows about him: one short line per thing in memory/memories.md, which he can read and edit.

Only the most useful lines go into every prompt (a fixed budget, so she never slows down however much she knows).
Everything else is found when it's relevant: recall() searches memories, the diary and old chats."""
import json
import re
import threading
from datetime import date, datetime

import config

FILE = config.MEMORY_DIR / "memories.md"
KINDS = {"about": "About him", "goal": "Goals and plans", "person": "People", "likes": "Likes and preferences",
         "project": "Projects and work", "event": "Events"}
WEIGHT = {"goal": 5, "about": 4, "project": 4, "person": 3, "likes": 3, "event": 2}
PICTURE_CHARS = 1500                  # about 400 tokens in every prompt
_lock = threading.RLock()
_LINE = re.compile(r"^- \[(\d{4}-\d\d-\d\d)\] (.+?)(?: \((told|noticed)\))?$")
_STOP = set("a an and are as at be been but by can did do does for from had has have he her him his how i if in is it its "
            "just like me my of on or our she so that the their them then there they this to u was we were what when where "
            "which who why will with would you your agastya iris about know tell remember said say please hey hi ok today "
            "really want wants much many long some any get got".split())


def words(text: str) -> set[str]:
    """The words that carry meaning, roughly stemmed so "playing" finds "plays"."""
    out = set()
    for w in re.findall(r"[a-z0-9]+", text.lower().replace("'", "")):
        if w not in _STOP and (len(w) > 1 or w.isdigit()):
            out.add(re.sub(r"(?:ing|ed|es|s)$", "", w) if len(w) > 4 else w)
    return out


def load() -> list[dict]:
    """[{kind, day, text, how}], oldest first within each kind."""
    try:
        lines = FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        lines = _from_old_notes()
    kind, out, names = "about", [], {v: k for k, v in KINDS.items()}
    for line in lines:
        if line.startswith("## "):
            kind = names.get(line[3:].strip(), "about")
        elif m := _LINE.match(line.strip()):
            out.append({"kind": kind, "day": m[1], "text": m[2], "how": m[3] or "told"})
        elif line.startswith("- "):                        # one he added by hand, without a date
            out.append({"kind": kind, "day": f"{date.today()}", "text": line[2:].strip(), "how": "told"})
    return out


def _from_old_notes() -> list[str]:
    try:
        return ["## " + KINDS["about"]] + config.NOTES_FILE.read_text(encoding="utf-8").splitlines()
    except FileNotFoundError:
        return []


def _write(items: list[dict]):
    parts = ["# What Iris knows about you", "Edit or delete any line. She reads this file fresh every time.", ""]
    for kind, title in KINDS.items():
        rows = [f"- [{m['day']}] {m['text']} ({m['how']})" for m in items if m["kind"] == kind]
        if rows:
            parts += [f"## {title}", *rows, ""]
    tmp = FILE.with_suffix(".tmp")
    tmp.write_text("\n".join(parts), encoding="utf-8")
    tmp.replace(FILE)


def _stripped(t: str) -> str:
    return " ".join(re.findall(r"[a-z0-9]+", t.lower()))


def similar(a: str, b: str) -> float:
    x, y = words(a), words(b)
    return len(x & y) / min(len(x), len(y)) if x and y else 0.0


def add(text: str, kind: str = "about", how: str = "told", day: str | None = None) -> bool:
    """Save one thing. False if she already knew it. A newer version of the same thing replaces the old one."""
    text = re.sub(r"\s+", " ", text).strip().rstrip(".")
    kind = kind if kind in KINDS else "about"
    if len(text) < 4 or len(text) > 240:
        return False
    with _lock:
        items = load()
        for m in items:
            if m["text"].lower() == text.lower():
                return False
            if m["kind"] == kind and kind != "event" and similar(m["text"], text) >= .8:
                if len(words(text)) < len(words(m["text"])) and words(text) <= words(m["text"]):
                    return False                           # says less than what she already has
                m.update(text=text, day=day or f"{date.today()}", how=how)
                _write(items)
                return True
        items.append({"kind": kind, "day": day or f"{date.today()}", "text": text, "how": how})
        _write(items)
    config.log(f"[memory] saved ({kind}): {text}")
    return True


def forget(query: str) -> list[str]:
    """Really delete the memories that match. Returns what went."""
    q = words(query)
    with _lock:
        items = load()
        gone = [m for m in items if q and len(q & words(m["text"])) / len(q) >= .6]
        if gone and len(gone) <= 3:
            _write([m for m in items if m not in gone])
            config.log(f"[memory] forgot {len(gone)}")
            return [m["text"] for m in gone]
    return []


def forget_last() -> str | None:
    with _lock:
        items = load()
        if not items:
            return None
        last = max(enumerate(items), key=lambda im: (im[1]["day"], im[0]))[1]
        _write([m for m in items if m is not last])
        return last["text"]


def _value(m: dict) -> float:
    try:
        age = (date.today() - date.fromisoformat(m["day"])).days
    except ValueError:
        age = 365
    fade = 7 if m["kind"] == "event" else 90               # events stop mattering quickly, who he is doesn't
    return WEIGHT[m["kind"]] * (.35 + .65 / (1 + max(age, 0) / fade))


def picture(limit: int = PICTURE_CHARS) -> str:
    """The image of him that's in every prompt: the most valuable lines that fit."""
    chosen, used = [], 0
    for m in sorted(load(), key=_value, reverse=True):
        line = f"- {m['text']}" + (f" ({m['day']})" if m["kind"] in ("event", "goal") else "")
        if used + len(line) > limit:
            continue
        chosen.append((list(KINDS).index(m["kind"]), line))
        used += len(line) + 1
    return "\n".join(line for _, line in sorted(chosen, key=lambda c: c[0]))


def recall(query: str, limit: int = 5, chats: bool = True) -> list[str]:
    """The most relevant memories, diary lines and things he said, each with its date."""
    q = words(query)
    if not q:
        return []
    found = [(len(q & words(m["text"])) / len(q) + .15, m["day"], m["text"]) for m in load()]
    if chats:
        from . import daily
        for f in daily.DAILY_DIR.glob("*.md") if daily.DAILY_DIR.exists() else ():
            found += [(len(q & words(ln)) / len(q), f.stem, f"diary: {ln.lstrip('- ')}")
                      for ln in f.read_text(encoding="utf-8").splitlines()[1:]]
        for f in daily.CONV_DIR.glob("*.jsonl") if daily.CONV_DIR.exists() else ():
            for ln in f.read_text(encoding="utf-8").splitlines():
                try:
                    you = json.loads(ln)["you"]
                except (ValueError, KeyError):
                    continue
                found.append((len(q & words(you)) / len(q), f.stem, f'he said: "{you[:220]}"'))
    need = .5 if len(q) > 1 else 1
    best = sorted((x for x in found if x[0] >= need), key=lambda x: (round(x[0], 1), x[1]), reverse=True)
    out = []
    for _, day, text in best:
        line = f"[{day}] {text}"
        if line not in out:
            out.append(line)
        if len(out) == limit:
            break
    return out
