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
        for p in (p1, p2, p3, p4, p5, p6, p7):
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
                     "next", "write an essay about time"]:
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
