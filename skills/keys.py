"""'Press enter', 'hit control s': pressed by code, because the 8B model often says it did without doing it.
Enter still waits for his yes (tools/confirm.py). Refused from the phone and in anti-cheat games."""
import re

from . import skill

_MOD = r"(?:ctrl|control|alt|shift|win|windows)"
_KEY = (r"(?:enter|return|tab|escape|esc|backspace|delete|home|end|space|page ?up|page ?down|"
        r"f1[0-2]|f[1-9]|(?:(?:the )?(?:left|right|up|down)(?: arrow)?)|[a-z0-9])")
_NAMED = r"(?:enter|return|tab|escape|esc|backspace|delete|home|end|space|page ?up|page ?down|f1[0-2]|f[1-9]|" \
         r"(?:left|right|up|down) arrow)"


@skill(rf"(?:press|hit|tap) (?:the )?(?P<combo>(?:{_MOD}(?: ?\+ ?| plus | and | )){{1,3}}{_KEY}|{_NAMED})(?: key| button)?"
       r"(?: (?:in|on|into) (?:this window|this|here|it|there)| here)?")
def press_keys(m, remote):
    from tools import confirm, hands
    from .media import _blocked_games, _front_app
    if remote:
        return "I can't press keys on your PC from your phone."
    app = _front_app()
    if app and app.lower() in _blocked_games():
        return f"Not while {app} is in front. Its anti-cheat could flag simulated key presses."
    combo = re.sub(r"\bpage (up|down)\b", r"page\1", m["combo"].replace(" arrow", "").replace("the ", ""))
    combo = "+".join(re.split(r" ?\+ ?| plus | and | ", combo)).replace("control", "ctrl")
    result = hands.press_keys(combo)
    return confirm.pending() or result                     # for Enter, the question itself
