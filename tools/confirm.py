"""Things that need his yes. The action is held here by code, so the model can ask but can never approve itself."""
import re
import threading
import time

EXPIRES = 60                       # seconds; an old "yes" must not trigger something he's forgotten about
YES = re.compile(r"(?:yes|yeah|yep|yup|confirm|go ahead|do it|sure|ok|okay)(?: (?:please|do it|go ahead|confirm|iris))*")
NO = re.compile(r"(?:no|nope|nah|cancel|don't|do not|stop|never ?mind)(?: (?:thanks|thank you|don't|cancel|iris))*")

_lock = threading.Lock()
_pending = None                    # (question, action, time)


def ask(question: str, action) -> str:
    """Hold `action` until he says yes. Returns what to tell the model."""
    global _pending
    with _lock:
        _pending = (question, action, time.time())
    return f"NOT done yet: it needs his yes. Ask him exactly this and nothing else: {question}"


def pending() -> str | None:
    """The question waiting for an answer, if any."""
    global _pending
    with _lock:
        if _pending and time.time() - _pending[2] > EXPIRES:
            _pending = None
        return _pending[0] if _pending else None


def answer(text: str) -> str | None:
    """His reply to the question: runs or drops the action and says what happened.
    None if nothing was waiting, or he said something else (which also drops it)."""
    global _pending
    if not pending():
        return None
    t = " ".join(re.findall(r"[a-z']+", text.lower().replace("’", "'")))
    with _lock:
        held, _pending = _pending, None
    if held and YES.fullmatch(t):
        return held[1]()
    if held and NO.fullmatch(t):
        return "Okay, I won't."
    return None
