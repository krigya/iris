"""Volume and media keys (play/pause, next, previous). Same keys as a keyboard's media buttons,
so they work with Spotify, YouTube, VLC etc. None of them can send or submit anything.
Refused from the phone (remote) and while an anti-cheat game is in front."""
import re
import time

from . import last, skill

VOL_UP, VOL_DOWN, VOL_MUTE = 0xAF, 0xAE, 0xAD
NEXT, PREV, PLAY_PAUSE = 0xB0, 0xB1, 0xB3
STEP = 2                     # each volume key press is 2% on Windows
FOLLOW_UP_SECONDS = 20       # "a bit more" counts as more volume for this long after a volume change


def _press(vk: int, times: int = 1):
    from tools.hands import _INPUT, _KEYB, _U, _send
    ext = 0x1                                            # KEYEVENTF_EXTENDEDKEY
    for _ in range(times):
        _send(_INPUT(type=1, u=_U(ki=_KEYB(wVk=vk, wScan=0, dwFlags=ext, time=0, dwExtraInfo=0))),
              _INPUT(type=1, u=_U(ki=_KEYB(wVk=vk, wScan=0, dwFlags=ext | 0x2, time=0, dwExtraInfo=0))))


def _front_app() -> str:
    from tools.hands import _where
    try:
        return _where()[0]
    except Exception:
        return ""


def _blocked_games() -> set[str]:
    from tools.hands import BLOCKED_GAMES          # same list as game_action (IRIS_NO_GAME_CONTROL)
    return BLOCKED_GAMES


def _blocked(remote: bool) -> str | None:
    if remote:
        return "I can't control the volume or media from your phone."
    app = _front_app()
    if app and app.lower() in _blocked_games():
        return f"Not while {app} is in front. Its anti-cheat could flag simulated key presses."
    return None


_BIT = r"(?: (?:a bit|a little(?: bit)?|slightly|a touch|a tad|a lot|loads))?"
_THING = r"(?:the )?(?:volume|sound|music|audio|it|that|spotify|this)"


@skill(rf"(?:turn|put|bring|crank|knock)(?: {_THING})? (?P<dir>up|down)(?: {_THING})?{_BIT}(?: more)?|"
       rf"(?:the )?(?:volume|sound) (?P<dir2>up|down){_BIT}|"
       rf"(?:make it |go )?(?:a (?:bit|little|lot) |slightly |much |even )?(?P<dir3>louder|quieter|softer)(?: please)?|"
       rf"(?:lower|raise|increase|decrease|reduce)(?: {_THING}){_BIT}|"
       rf"(?P<more>(?:a (?:bit|little|lot|touch|tad) |slightly |even |)more|again|(?:a bit|a little) more)")
def volume_step(m, remote):
    g = m.groupdict()
    if g.get("more") is not None:                         # only a follow-up to a volume change
        if last["name"] != "volume_step" or time.time() - last["time"] > FOLLOW_UP_SECONDS:
            return None
        direction = volume_step.direction
    else:
        word = (g.get("dir") or g.get("dir2") or g.get("dir3") or m.group(0))
        direction = "up" if re.search(r"\b(up|louder|raise|increase)\b", word) else "down"
    if (why := _blocked(remote)):
        return why
    presses = 5 if g.get("more") is None else 3        # 10%, or 6% for "a bit more"
    if re.search(r"\ba (?:bit|little|touch|tad)\b|slightly", m.group(0)):
        presses = 2
    if re.search(r"\ba lot\b|much|crank", m.group(0)):
        presses = 10
    _press(VOL_UP if direction == "up" else VOL_DOWN, presses)
    volume_step.direction = direction
    return "Turned it up." if direction == "up" else "Turned it down."


volume_step.direction = "up"


@skill(r"(?:set|put|change|turn)?(?: the)? ?(?:volume|sound)(?: to| at)? (?P<n>\d{1,3})(?: ?%| percent)?|"
       r"(?:set|put|change|turn) (?:it|the volume|volume) to (?P<n2>\d{1,3})(?: ?%| percent)?")
def volume_set(m, remote):
    n = int(m.group("n") or m.group("n2"))
    if n > 100:
        return None
    if (why := _blocked(remote)):
        return why
    _press(VOL_DOWN, 50)                                  # to 0, then up in 2% steps
    _press(VOL_UP, round(n / STEP))
    return f"Volume's at {n} percent."


@skill(r"(?:un)?mute(?: (?:the )?(?:volume|sound|audio|it|music|everything|my pc|the pc|the computer))?|"
       r"(?:turn )?(?:the )?sound (?:off|on)")
def mute(m, remote):
    if (why := _blocked(remote)):
        return why
    _press(VOL_MUTE)                                      # it's a toggle, same as the keyboard button
    return "Unmuted." if re.search(r"unmute|sound on", m.group(0)) else "Muted."


_MEDIA = r"(?: the| my)? (?:music|song|track|video|spotify|youtube|it|playback|this|podcast)"


# Bare "stop" / "continue" / "back" are left to the brain: they also mean "stop walking" (game_action) or
# "carry on talking".
@skill(rf"(?:pause|resume|unpause|play)(?:{_MEDIA})?|(?:stop|continue){_MEDIA}|(?:press |hit )?play ?/? ?pause")
def play_pause(m, remote):
    if (why := _blocked(remote)):
        return why
    _press(PLAY_PAUSE)                                    # Windows only has a toggle key
    word = m.group(0).split()[0]
    return {"pause": "Paused.", "stop": "Paused."}.get(word, "Playing.")


@skill(r"skip(?: (?:this|the|that))?(?: song| track| one| video)?|(?:play the |go to the )?next (?:song|track|video)")
def next_track(m, remote):
    if (why := _blocked(remote)):
        return why
    _press(NEXT)
    return "Skipped."


@skill(r"(?:go back|back) (?:a|one) (?:song|track)|(?:play the |go to the )?(?:previous|last) (?:song|track)(?: again)?")
def previous_track(m, remote):
    if (why := _blocked(remote)):
        return why
    _press(PREV, 2)          # one press restarts the current song in most players; two goes back
    return "Going back a track."
