"""Volume, media and lock.

Volume uses the Windows mixer directly (pycaw), so "set the volume to 30" is exact, "what's the volume" can be
answered, mute/unmute never toggle the wrong way, and one app (Spotify, Discord, Chrome...) can be turned up or
down on its own. Play/pause and "what's playing" use Windows' media controls (the panel under the volume flyout),
so "pause" never accidentally resumes. If either package is missing, the media keys are used as before.

None of these can send or submit anything. Anything that changes sound or playback is refused from the phone
(remote) and while an anti-cheat game is in front. Read-only questions ("what's playing", "what's the volume")
and locking the PC are allowed everywhere: they press nothing.

All Windows calls run on one background thread (COM and WinRT like a thread of their own) with a short timeout,
so a hung audio driver can't freeze Iris.
"""
import asyncio
import re
import threading
import time
from concurrent.futures import ThreadPoolExecutor

from . import last, skill
from .undo import can_undo

VOL_UP, VOL_DOWN, VOL_MUTE = 0xAF, 0xAE, 0xAD
NEXT, PREV, PLAY_PAUSE = 0xB0, 0xB1, 0xB3
STEP = 2                     # each volume key press is 2% on Windows
FOLLOW_UP_SECONDS = 20       # "a bit more" counts as more volume for this long after a volume change
TIMEOUT = 1.5                # seconds to wait for Windows before giving up

# What he says -> the process names of that app's audio
APPS = {"spotify": ("spotify.exe",), "discord": ("discord.exe",), "chrome": ("chrome.exe",),
        "edge": ("msedge.exe",), "firefox": ("firefox.exe",), "vlc": ("vlc.exe",), "teams": ("ms-teams.exe",),
        "steam": ("steam.exe", "steamwebhelper.exe")}
_NAMES = {"spotify": "Spotify", "discord": "Discord", "chrome": "Chrome", "edge": "Edge", "firefox": "Firefox",
          "vlc": "VLC", "teams": "Teams", "steam": "Steam"}
_APP = "(?:" + "|".join(APPS) + ")"


# ---------------------------------------------------------------- Windows plumbing (one worker thread)

def _com_init():
    try:
        import comtypes
        comtypes.CoInitializeEx(0)                           # COINIT_MULTITHREADED
    except Exception:
        pass


_worker = ThreadPoolExecutor(max_workers=1, thread_name_prefix="iris-media", initializer=_com_init)


def _run(fn, *args, timeout: float = TIMEOUT):
    return _worker.submit(fn, *args).result(timeout=timeout)


def _check(obj, wait: float) -> bool:
    """Is the package there? Cached once known; a probe that's merely slow (first import) is asked again later."""
    if obj._ok is None:
        try:
            obj._ok = _run(obj._probe, timeout=wait)
        except TimeoutError:
            return False
        except Exception:
            obj._ok = False
    return obj._ok


class SystemAudio:
    """The default speakers' volume plus per-app volume, through pycaw. Levels are 0-100."""

    def __init__(self):
        self._ok = None
        self._ep, self._ep_time = None, 0.0

    def available(self, wait: float = TIMEOUT) -> bool:
        return _check(self, wait)

    @staticmethod
    def _probe():
        from pycaw.pycaw import AudioUtilities               # noqa: F401
        return True

    def _endpoint(self):
        """The default speakers, re-read every 10 s so plugging in headphones is picked up."""
        if self._ep is None or time.time() - self._ep_time > 10:
            from pycaw.pycaw import AudioUtilities
            self._ep, self._ep_time = AudioUtilities.GetSpeakers().EndpointVolume, time.time()
        return self._ep

    def level(self) -> int:
        return _run(lambda: round(self._endpoint().GetMasterVolumeLevelScalar() * 100))

    def set_level(self, n: int):
        _run(lambda: self._endpoint().SetMasterVolumeLevelScalar(max(0, min(100, n)) / 100, None))

    def muted(self) -> bool:
        return _run(lambda: bool(self._endpoint().GetMute()))

    def set_mute(self, on: bool):
        _run(lambda: self._endpoint().SetMute(int(on), None))

    @staticmethod
    def _sessions(app: str):
        from pycaw.pycaw import AudioUtilities
        exes = APPS[app]
        out = []
        for s in AudioUtilities.GetAllSessions():
            try:
                if s.Process and s.Process.name().lower() in exes:
                    out.append(s.SimpleAudioVolume)
            except Exception:
                continue
        return out

    def app_level(self, app: str) -> int | None:
        def go():
            vols = self._sessions(app)
            return round(vols[0].GetMasterVolume() * 100) if vols else None
        return _run(go)

    def set_app_level(self, app: str, n: int) -> bool:
        def go():
            vols = self._sessions(app)
            for v in vols:
                v.SetMasterVolume(max(0, min(100, n)) / 100, None)
                v.SetMute(0, None)
            return bool(vols)
        return _run(go)

    def set_app_mute(self, app: str, on: bool) -> bool:
        def go():
            vols = self._sessions(app)
            for v in vols:
                v.SetMute(int(on), None)
            return bool(vols)
        return _run(go)


class NowPlaying:
    """Windows' current media session (Spotify, a YouTube tab, VLC...), through WinRT."""

    def __init__(self):
        self._mgr = None
        self._ok = None

    def available(self, wait: float = TIMEOUT) -> bool:
        return _check(self, wait)

    @staticmethod
    def _probe():
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager  # noqa: F401
        return True

    async def _session(self):
        from winrt.windows.media.control import GlobalSystemMediaTransportControlsSessionManager as Manager
        if self._mgr is None:
            self._mgr = await Manager.request_async()
        return self._mgr.get_current_session()

    def info(self) -> dict | None:
        """{"app", "title", "artist", "playing"} for the current session, or None if nothing's there."""
        async def go():
            s = await self._session()
            if s is None:
                return None
            props = await s.try_get_media_properties_async()
            status = int(s.get_playback_info().playback_status)          # 4 playing, 5 paused
            return {"app": app_name(s.source_app_user_model_id), "title": (props.title if props else "") or "",
                    "artist": (props.artist if props else "") or "", "playing": status == 4}
        return _run(lambda: asyncio.run(go()))

    def _act(self, name: str) -> bool:
        async def go():
            s = await self._session()
            return bool(s and await getattr(s, name)())
        return _run(lambda: asyncio.run(go()))

    def play(self) -> bool:
        return self._act("try_play_async")

    def pause(self) -> bool:
        return self._act("try_pause_async")


def app_name(aumid: str) -> str:
    """'Spotify.exe' / 'SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify' / 'Chrome' -> 'Spotify' / 'Chrome'."""
    a = (aumid or "").lower()
    for key, name in (("spotify", "Spotify"), ("chrome", "Chrome"), ("msedge", "Edge"), ("firefox", "Firefox"),
                      ("vlc", "VLC"), ("discord", "Discord"), ("zunemusic", "Media Player"),
                      ("zunevideo", "Media Player")):
        if key in a:
            return name
    return ""


audio = SystemAudio()
player = NowPlaying()


def _warm():
    try:
        audio.available(wait=15)                              # first import can be slow; don't hold up a command
        player.available(wait=15)
    except Exception:
        pass


threading.Thread(target=_warm, daemon=True, name="iris-media-warm").start()   # imports pycaw/winrt off the hot path


def _press(vk: int, times: int = 1):
    from tools.hands import _INPUT, _KEYB, _U, _send
    ext = 0x1                                            # KEYEVENTF_EXTENDEDKEY
    for _ in range(times):
        _send(_INPUT(type=1, u=_U(ki=_KEYB(wVk=vk, wScan=0, dwFlags=ext, time=0, dwExtraInfo=0))),
              _INPUT(type=1, u=_U(ki=_KEYB(wVk=vk, wScan=0, dwFlags=ext | 0x2, time=0, dwExtraInfo=0))))


def _lock() -> bool:
    import ctypes
    return bool(ctypes.windll.user32.LockWorkStation())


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


def _exact() -> bool:
    try:
        return audio.available()
    except Exception:
        return False


# ---------------------------------------------------------------- numbers ("thirty five percent")

_ONES = "one two three four five six seven eight nine".split()
_SMALL = {w: i for i, w in enumerate("zero one two three four five six seven eight nine ten eleven twelve thirteen "
                                     "fourteen fifteen sixteen seventeen eighteen nineteen".split())}
_TENS = {w: 10 * (i + 2) for i, w in enumerate("twenty thirty forty fifty sixty seventy eighty ninety".split())}
_PCT = (r"(?:\d{1,3}|(?:" + "|".join(_TENS) + r")(?:[ -](?:" + "|".join(_ONES) + r"))?|"
        r"(?:a |one )?hundred|" + "|".join(sorted(_SMALL, key=len, reverse=True)) + ")")


def _pct(word: str) -> int:
    w = word.strip().replace("-", " ")
    if w.isdigit():
        return int(w)
    if w.endswith("hundred"):
        return 100
    if w in _SMALL:
        return _SMALL[w]
    tens, _, ones = w.partition(" ")
    return _TENS[tens] + (_ONES.index(ones) + 1 if ones else 0)


# ---------------------------------------------------------------- volume

_BIT = r"(?: (?:a bit|a little(?: bit)?|slightly|a touch|a tad|a lot|loads))?"
_THING = rf"(?:the )?(?:volume|sound|music|audio|it|that|this|{_APP})"
_HOW = r"(?:a (?:bit|little|lot) |slightly |much |even )?"


def _step_size(text: str, follow_up: bool) -> int:
    """Percentage points: 10 normally, 6 for "more", 4 for "a bit", 20 for "a lot"."""
    if re.search(r"\ba (?:bit|little|touch|tad)\b|slightly", text):
        return 4
    if re.search(r"\ba lot\b|much|crank|loads", text):
        return 20
    return 6 if follow_up else 10


@skill(rf"(?:turn|put|bring|crank|knock)(?: {_THING})? (?P<dir>up|down)(?: {_THING})?{_BIT}(?: more)?|"
       rf"(?:the )?(?:volume|sound) (?P<dir2>up|down){_BIT}|"
       rf"(?:make (?:it|{_APP}) |go )?{_HOW}(?P<dir3>louder|quieter|softer)(?: please)?|"
       rf"(?:it's|it is|that's|this is|the (?:music|volume) is) (?:way |far |a (?:bit|little) |much )?too (?P<dir5>loud|noisy|quiet)(?:,? (?:sort|fix) it(?: out)?)?|"
       r"i can(?:'t| barely| hardly| not|not)(?: really)? (?P<dir6>hear) (?:this|it|that|anything|the music|you)(?:,? .{0,40})?|"
       rf"{_APP} {_HOW}(?P<dir4>louder|quieter|softer|up|down)|"
       rf"(?:lower|raise|increase|decrease|reduce)(?: {_THING}){_BIT}|"
       rf"(?P<more>(?:a (?:bit|little|lot|touch|tad) |slightly |even |)more|again|(?:a bit|a little) more)")
def volume_step(m, remote):
    g = m.groupdict()
    text = m.group(0)
    follow_up = g.get("more") is not None
    if follow_up:                                         # only a follow-up to a volume change
        if last["name"] != "volume_step" or time.time() - last["time"] > FOLLOW_UP_SECONDS:
            return None
        direction, app = volume_step.direction, volume_step.app
    else:
        word = g.get("dir") or g.get("dir2") or g.get("dir3") or g.get("dir4") or text
        direction = "up" if re.search(r"\b(up|louder|raise|increase)\b", word) else "down"
        if g.get("dir6"):
            direction = "up"
        if g.get("dir5"):
            direction = "down" if g["dir5"] != "quiet" else "up"
        app = next((a for a in APPS if re.search(rf"\b{a}\b", text)), None)
    if (why := _blocked(remote)):
        return why
    volume_step.direction, volume_step.app = direction, app
    points = _step_size(text, follow_up)
    if not _exact():                                      # no pycaw: media keys, 2% a press, whole system
        _press(VOL_UP if direction == "up" else VOL_DOWN, points // STEP)
        return "Turned it up." if direction == "up" else "Turned it down."
    sign = 1 if direction == "up" else -1
    if app:
        now = audio.app_level(app)
        if now is None:
            return f"{_NAMES[app]} isn't playing any sound right now."
        new = max(0, min(100, now + sign * points))
        audio.set_app_level(app, new)
        can_undo(f"{_NAMES[app]} is back at {now} percent", lambda: audio.set_app_level(app, now) and None)
        return f"Turned {_NAMES[app]} {direction} to {new} percent."
    now = audio.level()
    new = max(0, min(100, now + sign * points))
    if new != now:
        audio.set_level(new)
        can_undo(f"the volume is back at {now} percent", lambda: audio.set_level(now))
    if direction == "up" and audio.muted():
        audio.set_mute(False)                             # turning it up means he wants to hear it
    elif new == now:
        return "It's already at full volume." if direction == "up" else "It's already at zero."
    return f"Turned it {direction} to {new} percent."


volume_step.direction = "up"
volume_step.app = None


_WORD_LEVELS = {"max": 100, "maximum": 100, "full": 100, "full blast": 100, "half": 50, "zero": 0, "minimum": 0}
_WORDS = "(?:max|maximum|full blast|full|half|minimum|zero)"


def _pc(name: str) -> str:
    return rf"(?:(?:like|about|around|roughly|maybe) )?(?P<{name}>{_PCT})(?: ?%| percent)?(?: or so)?"



@skill(rf"(?:set|put|change|turn)?(?: the)? ?(?:volume|sound)(?: to| at| on)? {_pc('n')}|"
       rf"(?:set|put|change|turn|bring|increase|raise|lower|reduce|decrease)(?: up| down)? (?:it|the volume|volume|the sound)(?: up| down)? (?:to|at|on) "
       rf"{_pc('n2')}|"
       rf"(?:set|put|change|turn|bring)(?: up| down)? (?P<app>{_APP})(?: volume)?(?: up| down)? (?:to|at|on) "
       rf"{_pc('n3')}|"
       rf"(?P<app2>{_APP}) volume(?: to| at)? {_pc('n4')}|"
       rf"(?:set |put |turn )?(?:it |the volume |volume )?(?:to |at |on |up to )?(?P<w>{_WORDS}) (?:volume|sound)|"
       rf"(?:set |put |turn )?(?:the )?(?:volume|sound|it) (?:to |at |on |up to )?(?P<w2>{_WORDS})(?: volume)?|"
       rf"turn it (?:all the way|right) (?P<all>up|down)")
def volume_set(m, remote):
    g = m.groupdict()
    num = g.get("n") or g.get("n2") or g.get("n3") or g.get("n4")
    if num:
        n = _pct(num)
    elif g.get("all"):
        n = 100 if g["all"] == "up" else 0
    else:
        n = _WORD_LEVELS[g.get("w") or g.get("w2")]
    if n > 100:
        return None
    app = g.get("app") or g.get("app2")
    if (why := _blocked(remote)):
        return why
    if not _exact():
        _press(VOL_DOWN, 50)                              # to 0, then up in 2% steps
        _press(VOL_UP, round(n / STEP))
        return f"Volume's at {n} percent."
    if app:
        was = audio.app_level(app)
        if not audio.set_app_level(app, n):
            return f"{_NAMES[app]} isn't playing any sound right now."
        can_undo(f"{_NAMES[app]} is back at {was} percent", lambda: audio.set_app_level(app, was) and None)
        return f"{_NAMES[app]}'s at {n} percent."
    was = audio.level()
    audio.set_level(n)
    can_undo(f"the volume is back at {was} percent", lambda: audio.set_level(was))
    if n > 0 and audio.muted():
        audio.set_mute(False)
    return f"Volume's at {n} percent."


@skill(r"what(?:'s| is)(?: the| my)? (?:volume|sound level)(?: at| on| set to| up)?(?: right now)?|"
       r"how loud is (?:it|the volume|my volume)(?: right now)?|(?:what )?volume level|"
       r"what volume is it(?: on| at)?|is (?:it|the sound|the volume|my pc|the pc) muted|"
       r"what (?:the|my) volume is(?: at| on| set to)?")
def volume_query(m, remote):
    if not _exact():
        return "I can't read the volume on this PC. It needs pycaw installed."
    n, muted = audio.level(), audio.muted()
    if m.group(0).startswith("is "):
        return f"Yes, it's muted. Underneath it's at {n} percent." if muted else f"No, it's at {n} percent."
    return f"It's muted. Underneath it's at {n} percent." if muted else f"It's at {n} percent."


@skill(rf"(?P<un>un)?mute(?: (?:the )?(?:volume|sound|audio|it|music|everything|my pc|the pc|the computer))?|"
       rf"(?P<un2>un)?mute (?P<app>{_APP})|"
       r"(?:turn |switch )?(?:the )?sound (?P<onoff>off|on)")
def mute(m, remote):
    g = m.groupdict()
    on = not (g.get("un") or g.get("un2") or g.get("onoff") == "on")
    if (why := _blocked(remote)):
        return why
    if not _exact():
        _press(VOL_MUTE)                                  # it's a toggle, same as the keyboard button
        return "Muted." if on else "Unmuted."
    app = g.get("app")
    if app:
        if not audio.set_app_mute(app, on):
            return f"{_NAMES[app]} isn't playing any sound right now."
        return f"Muted {_NAMES[app]}." if on else f"Unmuted {_NAMES[app]}."
    if audio.muted() == on:
        return "It's already muted." if on else "It's not muted."
    audio.set_mute(on)
    can_undo("sound's back on" if on else "it's muted again", lambda: audio.set_mute(not on))
    return "Muted." if on else "Unmuted."


# ---------------------------------------------------------------- playback

_MEDIA = r"(?: the| my)? (?:music|song|track|video|spotify|youtube|it|playback|this|podcast)"


def _player_info():
    """The media session as a dict, None if there is none, False if Windows' media controls can't be reached."""
    try:
        return player.info() if player.available() else False
    except Exception:
        return False


# Bare "stop" / "continue" / "back" are left to the brain: they also mean "stop walking" (game_action) or
# "carry on talking".
@skill(rf"(?:pause|resume|unpause|play)(?:{_MEDIA})?|(?:stop|continue|kill|cut){_MEDIA}|"
       r"(?P<toggle>(?:press |hit )?play ?/? ?pause)")
def play_pause(m, remote):
    if (why := _blocked(remote)):
        return why
    want_pause = m.group(0).split()[0] in ("pause", "stop", "kill", "cut")
    info = None if m.group("toggle") else _player_info()
    if info:                                              # exact play or pause, never a blind toggle
        if want_pause and not info["playing"]:
            return "It's already paused."
        if not want_pause and info["playing"]:
            return "It's already playing."
        try:
            if player.pause() if want_pause else player.play():
                return "Paused." if want_pause else "Playing."
        except Exception:
            pass
    _press(PLAY_PAUSE)                                    # Windows only has a toggle key
    return "Paused." if want_pause else "Playing."


@skill(r"skip(?: (?:this|the|that))?(?: [a-z]+)? (?:song|track|one|video)|skip(?: this| that| it)?|(?:play the |go to the )?next (?:song|track|video)")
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


@skill(r"what(?:'s| is) (?:playing|currently playing|this song|the song|this track|this song called|this called)"
       r"(?: right now)?|what song is (?:this|playing|that)(?: called)?|what am i listening to|"
       r"who(?:'s| is) (?:singing|singing this|this by)|who sings (?:this|that)(?: song)?|name this song")
def now_playing(m, remote):
    info = _player_info()                                 # read-only: fine from the phone and in games
    if info is False:
        return "I can't see what's playing on this PC. It needs the winrt media package installed."
    if not info or not info["title"]:
        return "Nothing's playing right now."
    song = info["title"] + (f" by {info['artist']}" if info["artist"] else "")
    where = f" on {info['app']}" if info["app"] else ""
    return f"{song}{where}." if info["playing"] else f"Paused on {song}{where}."


# ---------------------------------------------------------------- lock

@skill(r"(?:.{3,40}, )?(?:lock|secure) (?:my|the|this) (?:pc|computer|laptop|screen|desktop)|lock (?:it|the screen)|lock screen")
def lock(m, remote):
    # Allowed from the phone: locking only takes access away, and "I left my PC open" is the reason to ask.
    _lock()
    return "Locked."
