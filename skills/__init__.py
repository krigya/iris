"""Fast-path skills: simple, common requests answered by code before the brain sees them.

No LLM call, so they take milliseconds instead of ~1 s and can't hallucinate. Each skill is a strict,
whole-sentence regex, so anything more complex ("what time is my lecture?") still goes to the brain.
The brain logs every skill reply into its history, so follow-ups ("and how long is left?") make sense.

Add a skill: decorate a function with @skill(pattern) in a module imported at the bottom of this file.
The function gets (match, remote) and returns the reply, or None to let the brain handle it.
"""
import re
import time
import traceback

import config

_SKILLS: list[tuple[str, re.Pattern, callable]] = []
last = {"name": None, "time": 0.0}          # the most recent skill, for "a bit more" style follow-ups

# Polite wrappers that don't change the meaning ("Hey, could you please tell me what time it is?")
_LEAD = re.compile(r"^(?:(?:hey|hi|ok|okay|iris|so|um+|uh+|right|and|also|please|"
                   r"can you|could you|can we|could we|let's|just|would you|will you|can i get|can i have|could i have|i need you to|i want you to|tell me|quickly)\b[\s,]*)+", re.IGNORECASE)
_TAIL = re.compile(r"[\s,]*\b(?:please|for me|iris|thanks|thank you|mate|now|right now|real quick|quickly)$",
                   re.IGNORECASE)


# How people type: "can u set a 30s timer pls"
_TEXTING = {"u": "you", "ur": "your", "pls": "please", "plz": "please", "thx": "thanks", "ty": "thanks", "whats": "what's",
            "wats": "what's", "hows": "how's", "gimme": "give me", "lemme": "let me", "cud": "could", "wud": "would",
            "cant": "can't", "vol": "volume", "rn": "right now"}
_TEXTING_RE = re.compile(r"\b(?:" + "|".join(_TEXTING) + r")\b(?!')")


def skill(pattern: str):
    def deco(fn):
        _SKILLS.append((fn.__name__, re.compile(pattern, re.IGNORECASE), fn))
        return fn
    return deco


def normalise(text: str) -> str:
    t = re.sub(r"\s+", " ", text.strip().lower().replace("’", "'"))
    t = t.strip(" ,.!?")
    t = _TEXTING_RE.sub(lambda m: _TEXTING[m[0]], t)
    t = re.sub(r"\b(?:main|master|system|pc)(?: system)? volume\b", "volume", t)
    for _ in range(3):                                   # "okay, please, can you ..."
        t = _TAIL.sub("", _LEAD.sub("", t)).strip(" ,.!?")
    return t


_text = ""


def original(lowered: str) -> str:
    """The same words with the capitals he used ("riya" -> "Riya")."""
    i = re.sub(r"\s+", " ", _text.replace("’", "'")).lower().find(lowered)
    return re.sub(r"\s+", " ", _text)[i:i + len(lowered)] if i >= 0 else lowered


def handle(text: str, remote: bool = False) -> str | None:
    """The skill's reply if one matches the whole request, else None (the brain answers)."""
    global _text
    _text = text
    t = normalise(text)
    if not t or len(t) > 200:
        return None
    for name, pattern, fn in _SKILLS:
        if len(t) > 80 and name not in ("remember", "remind"):           # long requests are never "simple"
            continue
        m = pattern.fullmatch(t)
        if not m:
            continue
        try:
            reply = fn(m, remote)
        except Exception as e:
            config.log(f"[skill] {name} failed: {e}\n{traceback.format_exc()}")
            reply = "Sorry, that didn't work."
        if reply:
            last.update(name=name, time=time.time())
            config.log(f"[skill] {name}: {text!r} -> {reply!r}")
            return reply
    return None


from . import model, clock, timers, reminders, media, keys, usage, weather, briefing, remember, undo, opening, sums  # noqa: E402,F401  (registration order = priority)
