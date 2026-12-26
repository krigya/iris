"""What the voice loop does with a sentence before the brain sees it: quit, sleep, or ignore it.
Plain text in, answer out (no mic or GPU), so it can be tested on things he's really said."""
import re

import skills

# Sentences around a command that don't change it ("Alright, thank you, go to sleep")
_POLITE = r"(?:(?:alright|all right|thanks|thank you|cheers|good ?night|that's all|that's it|you can|just|iris)[\s,.!]+)*"

# The WHOLE request has to be this. "How do I quit vim" or "turn off the lights" must never close her.
_QUIT = re.compile(_POLITE + r"(?:shut ?down|shut yourself down|power (?:down|off)|turn (?:yourself )?off|"
                   r"turn off|quit|exit|log off|go offline)(?: iris| yourself| completely)?", re.IGNORECASE)
# "I sleep" is how "Iris, sleep" gets misheard
_SLEEP = re.compile(_POLITE + r"(?:go (?:back )?(?:to )?sleep|(?:i )?sleep|(?:go (?:in)?to )?sleep mode|stop listening|"
                    r"wait for (?:the|your) wake word)(?: iris)?", re.IGNORECASE)

# Noises and reactions that aren't requests. Only used for follow-ups, where he hasn't said her name.
_NOISE = r"(?:m+|h+m+|mm+[ -]?h+m+|uh|um+|erm*|ah+|oh|ooh|wow|damn|whoa|haha|ha|sorry|hey i|and|so|bye)"
_REACTION = (r"(?:uh[ -]?huh|yeah|yep|yes|okay|ok|alright|all right|right|good|nice|cool|great|sure|no|nah|fine|"
             r"thanks|thank you|got it|okay i will|that's (?:insane|crazy|cool|good|nice|fine))")
_ONLY_NOISE = re.compile(rf"{_NOISE}(?: {_NOISE})*")
_ONLY_REACTION = re.compile(rf"(?:{_NOISE}|{_REACTION})(?: (?:{_NOISE}|{_REACTION}))*")

ECHO_GAP = 0.3               # speech starting this soon after she stops is probably her own voice


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9']+", text.lower().replace("’", "'"))


def wants_quit(command: str) -> bool:
    return bool(_QUIT.fullmatch(skills.normalise(command)))


def wants_sleep(command: str) -> bool:
    return bool(_SLEEP.fullmatch(skills.normalise(command)))


def wants_wake(command: str) -> bool:
    return skills.normalise(command) in ("wake up", "iris wake up", "wake up iris", "start listening")


def is_filler(text: str, last_reply: str = "") -> bool:
    """'Mm-hmm', 'damn', 'alright alright': nothing to answer. 'Yeah' and 'no' do count if she just asked something."""
    t = " ".join(re.findall(r"[a-z0-9'-]+", text.lower().replace("’", "'")))
    if not t or _ONLY_NOISE.fullmatch(t):
        return True
    return not last_reply.rstrip().endswith("?") and bool(_ONLY_REACTION.fullmatch(t))


def is_echo(text: str, last_reply: str, gap: float) -> bool:
    """True if the mic picked up her own voice: her words, starting as (or just after) she spoke.
    Timing matters: if he repeats a phrase she suggested, that's a real request."""
    said, heard = _words(last_reply), _words(text)
    if gap > ECHO_GAP or len(heard) < 2:
        return False
    return any(said[i:i + len(heard)] == heard for i in range(len(said) - len(heard) + 1))
