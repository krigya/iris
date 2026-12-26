"""'Undo that': takes back the last thing she did, if it can be. Other skills call can_undo() after acting."""
import time

from . import skill

LASTS = 300                        # seconds; undoing something from an hour ago would surprise him
_last = None                       # (what, how to take it back, when)


def can_undo(what: str, fn):
    global _last
    _last = (what, fn, time.time())


@skill(r"(?:undo|reverse|take back)(?: that| it| the last thing| what you (?:just )?did)?|put it back(?: how it was| to how it was)?|"
       r"(?:no,? )?i didn't (?:mean|want) that")
def undo(m, remote):
    global _last
    if remote:
        return "I can't undo things on your PC from your phone."
    if not _last or time.time() - _last[2] > LASTS:
        return "There's nothing recent I can undo."
    what, fn, _ = _last
    _last = None
    result = fn()
    return result if isinstance(result, str) else f"Undone: {what}."
