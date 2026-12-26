"""'Remember that ...', 'forget that' and 'forget about ...': done by code, so they really happen."""
import re

from memory import store
from . import skill

_LAST = {"text": None}


def _about_him(text: str) -> str:
    """'my sister is called Riya' -> 'His sister is called Riya'."""
    swaps = {"my": "his", "i'm": "he's", "im": "he's", "i": "he", "me": "him", "mine": "his", "i've": "he's", "i'll": "he'll"}
    t = re.sub(r"\b(?:i am)\b", "he is", text, flags=re.IGNORECASE)
    t = re.sub(r"\bi (like|love|hate|prefer|want|need|have|play|study|work|live|go)\b",
               lambda m: "he " + {"have": "has", "study": "studies", "go": "goes"}.get(m[1].lower(), m[1].lower() + "s"), t,
               flags=re.IGNORECASE)
    t = re.sub(r"[A-Za-z]+(?:'[a-z]+)?", lambda m: swaps.get(m[0].lower(), m[0]), t)
    return t[0].upper() + t[1:]


@skill(r"(?:remember|note|don't forget|make a note|(?:just )?(?:so )?you know|fyi|for future reference|btw|by the way)(?: that| this)?[:,]? (?P<what>(?!to |when |the time |how |what |who |where |if |about )"
       r".*\b(?:is|are|was|i|i'm|im|my|has|have|likes?|loves?|hates?|starts?|ends?|moved|changed|got)\b.*)")
def remember(m, remote):
    from . import original
    text = original(m["what"])
    kind = "event" if re.search(r"\b(?:\d{1,2}(?:st|nd|rd|th)|jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|tomorrow|exam|deadline|due)",
                                text, re.IGNORECASE) else "likes" if re.search(r"\b(?:like|love|hate|prefer|favou?rite)", text, re.IGNORECASE) else "about"
    fact = _about_him(text)
    _LAST["text"] = fact
    if not store.add(fact, kind):
        return "I already had that."
    from .undo import can_undo
    can_undo(f"I've forgotten that {fact[0].lower() + fact[1:]}", lambda: store.forget_last() and None)
    return "Got it, I'll remember that."


@skill(r"forget (?:that|it|what i just (?:said|told you))")
def forget_that(m, remote):
    gone = store.forget_last() if _LAST["text"] else None
    _LAST["text"] = None
    return f"Forgotten: {gone}." if gone else None          # nothing just saved: "forget it" means "never mind"


@skill(r"(?:forget|delete)(?: everything| what you know)?(?: about| that) (?P<what>.{3,60})")
def forget_about(m, remote):
    gone = store.forget(m["what"])
    return f"Forgotten: {'; '.join(gone)}." if gone else f"I don't have a saved memory that clearly matches that."
