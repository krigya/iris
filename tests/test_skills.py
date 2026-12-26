"""Fast-path skill tests. No mic, GPU, Ollama or key presses needed:
    python -m unittest tests.test_skills -v"""
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from datetime import datetime
from unittest import mock

import skills
from integrations import notify
from skills import clock, media, timers


class FakeAudio:
    """Stands in for pycaw: a master level, a mute flag and per-app levels."""
    def __init__(self, ok=True, level=40, muted=False, apps=None):
        self.ok, self.lvl, self.mute, self.apps, self.app_muted = ok, level, muted, dict(apps or {}), {}

    def available(self, wait=None): return self.ok
    def level(self): return self.lvl
    def set_level(self, n): self.lvl = max(0, min(100, n))
    def muted(self): return self.mute
    def set_mute(self, on): self.mute = on
    def app_level(self, app): return self.apps.get(app)

    def set_app_level(self, app, n):
        if app not in self.apps:
            return False
        self.apps[app] = n
        return True

    def set_app_mute(self, app, on):
        if app not in self.apps:
            return False
        self.app_muted[app] = on
        return True


class FakePlayer:
    """Stands in for Windows' media controls."""
    def __init__(self, ok=True, info=None):
        self.ok, self.now, self.calls = ok, info, []

    def available(self, wait=None): return self.ok
    def info(self): return dict(self.now) if self.now else None

    def play(self):
        self.calls.append("play")
        self.now["playing"] = True
        return True

    def pause(self):
        self.calls.append("pause")
        self.now["playing"] = False
        return True


class Base(unittest.TestCase):
    def setUp(self):
        self.pressed = []
        p1 = mock.patch.object(media, "_press", lambda vk, times=1: self.pressed.append((vk, times)))
        p2 = mock.patch.object(media, "_front_app", return_value="Chrome")
        p3 = mock.patch("config.log")
        p4 = mock.patch.object(media, "_blocked_games", return_value={"valorant", "overwatch 2"})
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.phone = []
        p5 = mock.patch.object(timers, "STORE", Path(self.tmp.name) / "timers.json")   # never the real file
        p6 = mock.patch.object(timers, "notify_phone", self.phone.append)              # never the real bot
        p7 = mock.patch.object(timers, "_loaded", True)
        self.audio, self.player, self.locked = FakeAudio(ok=False), FakePlayer(ok=False), []
        p8 = mock.patch.object(media, "audio", self.audio)               # no pycaw: the media-key fallback
        p9 = mock.patch.object(media, "player", self.player)             # no WinRT media controls
        p10 = mock.patch.object(media, "_lock", lambda: self.locked.append(1) or True)
        for p in (p1, p2, p3, p4, p5, p6, p7, p8, p9, p10):
            p.start()
            self.addCleanup(p.stop)
        for tid, _ in timers.running():
            timers.cancel(tid)
        skills.last.update(name=None, time=0)


class Routing(Base):
    def test_left_for_the_brain(self):
        for text in ["what time is my lecture", "what's the time difference with Tokyo", "stop", "continue",
                     "back", "play despacito on spotify", "explain the volume of a sphere", "turn left",
                     "what day is my exam", "how are you", "more", "again", "set a timer",
                     "remind me in 10 minutes to call mum", "what are you", "time to go",
                     "next", "write an essay about time", "lock in", "what's on",
                     "turn it up to eleven out of ten", "play despacito"]:
            self.assertIsNone(skills.handle(text), text)
        self.assertEqual(self.pressed, [])

    def test_polite_wrappers(self):
        self.assertTrue(skills.handle("Hey, could you please tell me what time it is?").startswith("It's"))
        self.assertTrue(skills.handle("Okay, what's the date today?").startswith("It's"))


class Clock(Base):
    def test_spoken_time(self):
        cases = {(10, 0): "ten o'clock", (10, 15): "quarter past ten", (14, 30): "half past two",
                 (9, 45): "quarter to ten", (10, 17): "ten seventeen", (0, 5): "five past twelve",
                 (11, 50): "ten to twelve", (12, 45): "quarter to one", (13, 7): "one oh seven",
                 (23, 45): "quarter to twelve"}
        for (h, m), want in cases.items():
            self.assertEqual(clock.spoken_time(datetime(2026, 12, 12, h, m)), want)

    def test_date(self):
        self.assertEqual(clock.spoken_date(datetime(2026, 12, 12)), "Saturday the twelfth of December")
        for t in ["what's the date", "what day is it", "today's date", "what is today"]:
            self.assertTrue(skills.handle(t).startswith("It's "), t)

    def test_time_phrases(self):
        for t in ["what time is it", "What's the time?", "time", "what time is it right now", "got the time"]:
            self.assertRegex(skills.handle(t), r"^It's .+ (in the|at night)", t)


class Timers(Base):
    def test_parse(self):
        cases = {"5 minutes": 300, "five minutes": 300, "an hour and a half": 5400, "1 hour 30 minutes": 5400,
                 "half an hour": 1800, "90 seconds": 90, "2 and a half minutes": 150, "1.5 hours": 5400,
                 "twenty five minutes": 1500, "a minute": 60, "10 mins": 600, "1 hour and 5 minutes": 3900}
        for text, secs in cases.items():
            self.assertEqual(timers.parse_duration(text), secs, text)

    def test_set_check_cancel(self):
        self.assertEqual(skills.handle("set a timer for 5 minutes"), "Timer set for 5 minutes.")
        self.assertEqual(skills.handle("10 minute timer"), "Timer set for 10 minutes. That's 2 running.")
        self.assertIn("left on your 5 minute timer", skills.handle("how long is left on my timer"))
        self.assertEqual(skills.handle("cancel the 5 minute timer"), "Cancelled your 5 minute timer.")
        self.assertEqual(skills.handle("cancel the timer"), "Timer cancelled.")
        self.assertEqual(skills.handle("any timers running"), "You don't have any timers running.")
        self.assertEqual(skills.handle("cancel my timer"), "There aren't any timers running.")

    def test_variants(self):
        for t in ["start a 20 second timer", "timer for 3 minutes", "set me a timer for half an hour",
                  "put on a timer for an hour and a half", "set a timer for twenty five minutes"]:
            self.assertTrue(skills.handle(t).startswith("Timer set"), t)

    def test_rings(self):
        rang = []
        with mock.patch.object(timers, "on_ring", rang.append):
            timers.start(1)
            time.sleep(1.3)
        self.assertEqual(rang, ["Agastya, your 1 second timer is done."])
        self.assertEqual(timers.running(), [])
        time.sleep(0.1)
        self.assertEqual(self.phone, ["Agastya, your 1 second timer is done."])     # also rang on Telegram


class TimerStore(Base):
    def saved(self):
        return json.loads(timers.STORE.read_text(encoding="utf-8"))["timers"]

    def test_saved_and_cancelled(self):
        skills.handle("set a timer for 5 minutes")
        skills.handle("set a timer for 10 minutes")
        self.assertEqual(sorted(t["seconds"] for t in self.saved()), [300, 600])
        skills.handle("cancel the 5 minute timer")
        self.assertEqual([t["seconds"] for t in self.saved()], [600])
        skills.handle("cancel all timers")
        self.assertEqual(self.saved(), [])

    def test_restore_after_restart(self):
        now = time.time()
        timers.STORE.write_text(json.dumps({"next_id": 9, "timers": [
            {"id": 5, "seconds": 600, "end": now + 1},              # still running -> restarted
            {"id": 6, "seconds": 300, "end": now - 120},            # ended while off -> announced now
            {"id": 7, "seconds": 60, "end": now - 7 * 3600},        # ended long ago -> dropped quietly
            {"id": "junk"}]}), encoding="utf-8")
        rang = []
        with mock.patch.object(timers, "on_ring", rang.append), mock.patch.object(timers, "_loaded", False):
            self.assertEqual(timers.restore(), 1)
            self.assertEqual(timers.restore(), 0)                    # only once
            self.assertEqual(len(rang), 1)
            self.assertIn("your 5 minute timer finished while I was off, at", rang[0])
            self.assertEqual([t["id"] for t in self.saved()], [5])
            self.assertIn("left on your 10 minute timer", skills.handle("how long is left on my timer"))
            self.assertEqual(timers.start(30), 9)                    # ids never collide with restored ones
            timers.cancel(9)
            time.sleep(1.3)
        self.assertEqual(rang[-1], "Agastya, your 10 minute timer is done.")
        self.assertEqual(self.saved(), [])
        time.sleep(0.1)
        self.assertEqual(len(self.phone), 2)

    def test_lazy_restore_keeps_saved_timers(self):
        """Setting a timer before the voice loop restores must not wipe the saved ones."""
        timers.STORE.write_text(json.dumps({"next_id": 2, "timers": [
            {"id": 1, "seconds": 900, "end": time.time() + 900}]}), encoding="utf-8")
        with mock.patch.object(timers, "_loaded", False):
            self.assertEqual(skills.handle("set a timer for 5 minutes"), "Timer set for 5 minutes. That's 2 running.")
        self.assertEqual(sorted(t["seconds"] for t in self.saved()), [300, 900])

    def test_bad_file_ignored(self):
        timers.STORE.write_text("{not json", encoding="utf-8")
        with mock.patch.object(timers, "_loaded", False):
            self.assertEqual(timers.restore(), 0)
            self.assertEqual(skills.handle("set a timer for 5 minutes"), "Timer set for 5 minutes.")
        self.assertEqual(len(self.saved()), 1)

    def test_phone_failure_doesnt_stop_ring(self):
        rang = []
        def boom(text):
            raise OSError("no internet")
        with mock.patch.object(timers, "on_ring", rang.append), mock.patch.object(timers, "notify_phone", boom):
            timers._announce("done")
            time.sleep(0.1)
        self.assertEqual(rang, ["done"])


class Telegram(unittest.TestCase):
    def test_not_configured(self):
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "", "TELEGRAM_CHAT_ID": ""}), \
             mock.patch("urllib.request.urlopen") as op:
            self.assertFalse(notify.telegram("hi"))
            op.assert_not_called()

    def test_sends(self):
        resp = mock.MagicMock()
        resp.__enter__.return_value.read.return_value = b'{"ok": true}'
        with mock.patch.dict(os.environ, {"TELEGRAM_BOT_TOKEN": "123:abc", "TELEGRAM_CHAT_ID": "42"}), \
             mock.patch("urllib.request.urlopen", return_value=resp) as op:
            self.assertTrue(notify.telegram("timer done"))
        req = op.call_args[0][0]
        self.assertEqual(req.full_url, "https://api.telegram.org/bot123:abc/sendMessage")
        self.assertEqual(req.data, b"chat_id=42&text=timer+done")


class Media(Base):
    def test_volume(self):
        self.assertEqual(skills.handle("turn the volume up"), "Turned it up.")
        self.assertEqual(self.pressed[-1], (media.VOL_UP, 5))
        self.assertEqual(skills.handle("a bit more"), "Turned it up.")       # follow-up
        self.assertEqual(self.pressed[-1], (media.VOL_UP, 2))
        self.assertEqual(skills.handle("more"), "Turned it up.")
        self.assertEqual(self.pressed[-1], (media.VOL_UP, 3))
        self.assertEqual(skills.handle("turn it down a bit"), "Turned it down.")
        self.assertEqual(self.pressed[-1], (media.VOL_DOWN, 2))
        self.assertEqual(skills.handle("louder"), "Turned it up.")
        self.assertEqual(skills.handle("quieter"), "Turned it down.")

    def test_volume_set(self):
        self.assertEqual(skills.handle("set the volume to 30"), "Volume's at 30 percent.")
        self.assertEqual(self.pressed, [(media.VOL_DOWN, 50), (media.VOL_UP, 15)])
        self.assertIsNone(skills.handle("set the volume to 300"))

    def test_media_keys(self):
        self.assertEqual(skills.handle("pause"), "Paused.")
        self.assertEqual(skills.handle("pause the music"), "Paused.")
        self.assertEqual(skills.handle("play"), "Playing.")
        self.assertEqual(skills.handle("stop the music"), "Paused.")
        self.assertEqual(skills.handle("skip this song"), "Skipped.")
        self.assertEqual(skills.handle("next song"), "Skipped.")
        self.assertEqual(skills.handle("previous track"), "Going back a track.")
        self.assertEqual(skills.handle("mute"), "Muted.")
        self.assertEqual(skills.handle("unmute"), "Unmuted.")
        self.assertEqual([vk for vk, _ in self.pressed],
                         [media.PLAY_PAUSE] * 4 + [media.NEXT] * 2 + [media.PREV, media.VOL_MUTE, media.VOL_MUTE])

    def test_blocked_in_anticheat_game(self):
        with mock.patch.object(media, "_front_app", return_value="Valorant"):
            self.assertIn("anti-cheat", skills.handle("turn the volume down"))
            self.assertIn("anti-cheat", skills.handle("pause"))
        self.assertEqual(self.pressed, [])

    def test_blocked_from_phone(self):
        self.assertIn("phone", skills.handle("turn the volume up", remote=True))
        self.assertEqual(self.pressed, [])
        self.assertTrue(skills.handle("what time is it", remote=True).startswith("It's"))


class ExactVolume(Base):
    """With pycaw: real levels, explicit mute, per-app volume. No key presses at all."""
    def setUp(self):
        super().setUp()
        self.audio.ok = True
        self.audio.apps = {"spotify": 80}

    def test_steps(self):
        self.assertEqual(skills.handle("turn the volume up"), "Turned it up to 50 percent.")
        self.assertEqual(skills.handle("a bit more"), "Turned it up to 54 percent.")
        self.assertEqual(skills.handle("more"), "Turned it up to 60 percent.")
        self.assertEqual(skills.handle("turn it down a lot"), "Turned it down to 40 percent.")
        self.assertEqual(skills.handle("quieter"), "Turned it down to 30 percent.")
        self.audio.lvl = 100
        self.assertEqual(skills.handle("louder"), "It's already at full volume.")
        self.assertEqual(self.pressed, [])

    def test_up_unmutes(self):
        self.audio.mute = True
        self.assertEqual(skills.handle("volume up"), "Turned it up to 50 percent.")
        self.assertFalse(self.audio.mute)

    def test_set(self):
        cases = {"set the volume to 30": 30, "volume 75": 75, "volume to thirty five": 35, "volume at 5%": 5,
                 "max volume": 100, "turn it all the way up": 100, "half volume": 50, "set volume to max": 100,
                 "put the volume on full blast": 100, "volume to a hundred percent": 100, "volume zero": 0,
                 "set it to sixty": 60, "turn down the volume to about 50": 50, "turn the volume up to like 80": 80,
                 "bring the volume down to 20 or so": 20}
        for text, n in cases.items():
            self.assertEqual(skills.handle(text), f"Volume's at {n} percent.", text)
            self.assertEqual(self.audio.lvl, n, text)
        self.assertIsNone(skills.handle("set the volume to 300"))
        self.assertEqual(self.pressed, [])

    def test_query(self):
        self.assertEqual(skills.handle("what's the volume"), "It's at 40 percent.")
        self.assertEqual(skills.handle("how loud is it"), "It's at 40 percent.")
        self.assertEqual(skills.handle("Can you tell me what the volume is?"), "It's at 40 percent.")
        self.audio.mute = True
        self.assertEqual(skills.handle("what is the volume at"), "It's muted. Underneath it's at 40 percent.")
        self.assertEqual(skills.handle("is it muted"), "Yes, it's muted. Underneath it's at 40 percent.")
        self.assertIsNone(skills.handle("what's the volume of a sphere"))

    def test_query_allowed_in_game_and_from_phone(self):
        with mock.patch.object(media, "_front_app", return_value="Valorant"):
            self.assertEqual(skills.handle("what's the volume"), "It's at 40 percent.")
        self.assertEqual(skills.handle("what's the volume", remote=True), "It's at 40 percent.")

    def test_mute_is_explicit(self):
        self.assertEqual(skills.handle("unmute"), "It's not muted.")
        self.assertEqual(skills.handle("mute"), "Muted.")
        self.assertEqual(skills.handle("mute the sound"), "It's already muted.")
        self.assertTrue(self.audio.mute)
        self.assertEqual(skills.handle("sound on"), "Unmuted.")
        self.assertFalse(self.audio.mute)
        self.assertEqual(skills.handle("turn the sound off"), "Muted.")

    def test_per_app(self):
        self.assertEqual(skills.handle("turn spotify down"), "Turned Spotify down to 70 percent.")
        self.assertEqual(skills.handle("a bit more"), "Turned Spotify down to 66 percent.")    # same app
        self.assertEqual(skills.handle("spotify louder"), "Turned Spotify up to 76 percent.")
        self.assertEqual(skills.handle("make spotify a bit quieter"), "Turned Spotify down to 72 percent.")
        self.assertEqual(skills.handle("set spotify to 20"), "Spotify's at 20 percent.")
        self.assertEqual(skills.handle("spotify volume 50"), "Spotify's at 50 percent.")
        self.assertEqual(skills.handle("Can you turn down Spotify to like 30?"), "Spotify's at 30 percent.")
        self.assertEqual(skills.handle("turn chrome down to 50"), "Chrome isn't playing any sound right now.")
        self.assertEqual(skills.handle("mute spotify"), "Muted Spotify.")
        self.assertEqual(skills.handle("turn discord down"), "Discord isn't playing any sound right now.")
        self.assertEqual(skills.handle("mute discord"), "Discord isn't playing any sound right now.")
        self.assertEqual(self.audio.lvl, 40)                        # master never touched
        self.assertEqual(self.pressed, [])

    def test_blocked(self):
        self.assertIn("phone", skills.handle("set the volume to 10", remote=True))
        self.assertIn("phone", skills.handle("mute spotify", remote=True))
        with mock.patch.object(media, "_front_app", return_value="Valorant"):
            self.assertIn("anti-cheat", skills.handle("turn spotify up"))
            self.assertIn("anti-cheat", skills.handle("mute"))
        self.assertEqual((self.audio.lvl, self.audio.mute, self.audio.apps), (40, False, {"spotify": 80}))


class Playback(Base):
    """With Windows' media controls: exact play/pause and "what's playing"."""
    def setUp(self):
        super().setUp()
        self.player.ok = True
        self.player.now = {"app": "Spotify", "title": "Clair de Lune", "artist": "Debussy", "playing": True}

    def test_pause_never_resumes(self):
        self.assertEqual(skills.handle("pause"), "Paused.")
        self.assertEqual(skills.handle("pause the music"), "It's already paused.")
        self.assertEqual(skills.handle("play"), "Playing.")
        self.assertEqual(skills.handle("resume"), "It's already playing.")
        self.assertEqual(self.player.calls, ["pause", "play"])
        self.assertEqual(self.pressed, [])

    def test_toggle_and_nothing_playing_use_the_key(self):
        self.assertEqual(skills.handle("play pause"), "Playing.")
        self.player.now = None
        self.assertEqual(skills.handle("pause"), "Paused.")
        self.assertEqual(self.pressed, [(media.PLAY_PAUSE, 1)] * 2)

    def test_now_playing(self):
        for t in ["what's playing", "what song is this", "what am i listening to", "who sings this",
                  "what is this song called", "what's this song"]:
            self.assertEqual(skills.handle(t), "Clair de Lune by Debussy on Spotify.", t)
        self.player.now.update(playing=False, artist="", app="")
        self.assertEqual(skills.handle("what's playing"), "Paused on Clair de Lune.")
        self.player.now = None
        self.assertEqual(skills.handle("what's playing"), "Nothing's playing right now.")
        self.player.ok = False
        self.assertIn("can't see", skills.handle("what's playing"))

    def test_now_playing_allowed_in_game_and_from_phone(self):
        with mock.patch.object(media, "_front_app", return_value="Valorant"):
            self.assertIn("Clair de Lune", skills.handle("what's playing"))
        self.assertIn("Clair de Lune", skills.handle("what song is this", remote=True))
        self.assertIn("phone", skills.handle("pause", remote=True))
        self.assertEqual(self.player.calls, [])

    def test_app_names(self):
        self.assertEqual(media.app_name("Spotify.exe"), "Spotify")
        self.assertEqual(media.app_name("SpotifyAB.SpotifyMusic_zpdnekdrzrea0!Spotify"), "Spotify")
        self.assertEqual(media.app_name("Chrome"), "Chrome")
        self.assertEqual(media.app_name("MSEdge"), "Edge")
        self.assertEqual(media.app_name("Microsoft.ZuneMusic_8wekyb3d8bbwe!Microsoft.ZuneMusic"), "Media Player")
        self.assertEqual(media.app_name("something.else"), "")


class Lock(Base):
    def test_lock(self):
        for t in ["lock my pc", "lock the computer", "lock the screen", "lock screen"]:
            self.assertEqual(skills.handle(t), "Locked.", t)
        self.assertEqual(skills.handle("lock my pc", remote=True), "Locked.")      # allowed from the phone
        self.assertEqual(len(self.locked), 5)
        self.assertIsNone(skills.handle("lock in"))
        self.assertIsNone(skills.handle("lock the door"))


class Numbers(unittest.TestCase):
    def test_pct(self):
        for w, n in {"30": 30, "thirty": 30, "thirty five": 35, "thirty-five": 35, "seventy two": 72,
                     "a hundred": 100, "hundred": 100, "nineteen": 19, "zero": 0, "ninety nine": 99}.items():
            self.assertEqual(media._pct(w), n, w)


class Model(Base):
    def test_which_model(self):
        with mock.patch("config.BASE_URL", "http://127.0.0.1:11434"), \
             mock.patch("config.FAST_MODEL", "qwen3-vl:8b-instruct"), \
             mock.patch("config.SMART_MODEL", "qwen3-vl:8b-instruct"):
            self.assertEqual(skills.handle("which model are you using"),
                             "I'm running Qwen3 VL 8B, locally on your GPU through Ollama.")
            self.assertIsNotNone(skills.handle("what AI are you running on"))
        with mock.patch("config.BASE_URL", None), mock.patch("config.FAST_MODEL", "claude-haiku-5-5"), \
             mock.patch("config.SMART_MODEL", "claude-sonnet-5-5"):
            self.assertEqual(skills.handle("what model do you use"),
                             "Everyday replies use Claude Haiku 5.5 and harder ones use Claude Sonnet 5.5, "
                             "through the Claude API.")


class SpeedTest(Base):
    def test_fast(self):
        t = time.perf_counter()
        for _ in range(100):
            skills.handle("what time is it")
            skills.handle("explain quantum tunnelling to me like I'm five")   # falls through
        self.assertLess((time.perf_counter() - t) / 200, 0.002)            # < 2 ms per message


if __name__ == "__main__":
    unittest.main()
