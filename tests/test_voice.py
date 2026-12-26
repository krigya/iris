"""Sleep, quit, filler and echo tests, using things Whisper really heard. No mic or GPU needed:
    python -m unittest tests.test_voice -v"""
import sys
import unittest
from unittest import mock

import numpy as np

import skills
from tests.test_skills import Base as SkillBase
from voice import intent, loop, mic


class Commands(unittest.TestCase):
    def test_sleep(self):
        for t in ["Go sleep.", "I sleep.", "go to sleep", "stop listening", "Alright, thank you, go to sleep now",
                  "Alright, thank you wait for the wake word"]:
            self.assertTrue(intent.wants_sleep(t), t)
        for t in ["how do I go to sleep faster", "how much sleep did I get", "put my PC in sleep mode at ten"]:
            self.assertFalse(intent.wants_sleep(t), t)

    def test_quit(self):
        for t in ["shut down", "Shutdown.", "quit", "power off", "turn yourself off", "thanks, shut down please"]:
            self.assertTrue(intent.wants_quit(t), t)
        for t in ["how do I quit vim", "turn off the lights", "what did the exit poll say", "shut down my PC",
                  "does the reactor shut down", "should I quit chess"]:
            self.assertFalse(intent.wants_quit(t), t)

    def test_filler(self):
        for t in ["Mm-hmm.", "Uh-huh.", "Mmm.", "Damn.", "Alright, alright, alright.", "That's insane.", "Sorry.",
                  "Okay, I will.", "Hey, I..."]:
            self.assertTrue(intent.is_filler(t, "Fortnite's open."), t)
        for t in ["Give me the final answer", "stop", "What?", "a bit more", "pause"]:
            self.assertFalse(intent.is_filler(t, "Fortnite's open."), t)
        self.assertFalse(intent.is_filler("Yeah.", "Want me to open it?"))

    def test_echo(self):
        said = "You could say, turn the volume down."
        self.assertTrue(intent.is_echo("Turn the volume down.", said, gap=0.1))
        self.assertFalse(intent.is_echo("Turn the volume down.", said, gap=1.0))      # him, taking the suggestion
        self.assertFalse(intent.is_echo("Down.", said, gap=0.1))


class Microphone(unittest.TestCase):
    """26 Dec 2026: Windows' default mic was a phone webcam app sending silence, and she never said so."""

    def pick(self, default, *names, want=""):
        devices = [{"name": n, "max_input_channels": 1, "hostapi": 0} for n in names]
        devices.append({"name": "Headset Microphone (other API)", "max_input_channels": 1, "hostapi": 2})

        def query(kind=None):
            return devices[names.index(default)] if kind else devices
        with mock.patch.object(mic.sd, "query_devices", query), mock.patch.object(mic, "MIC", want):
            return mic.pick_mic()

    def test_picks_a_real_mic(self):
        mapper, iriun = "Microsoft Sound Mapper - Input", "Microphone (Iriun Webcam)"
        headset, usb = "Headset Microphone (SteelSeries", "Microphone (USB)"
        self.assertEqual(self.pick(iriun, mapper, iriun, headset), (2, headset))
        self.assertEqual(self.pick(usb, mapper, headset, usb), (None, usb))             # his default is respected
        self.assertEqual(self.pick(iriun, mapper, iriun), (None, iriun))                # nothing better
        self.assertEqual(self.pick(usb, headset, usb, want="steelseries"), (0, headset))
        self.assertEqual(self.pick(headset, headset, iriun, want="iriun"), (1, iriun))  # he asked for it
        self.assertEqual(self.pick(usb, headset, usb, want="unplugged"), (None, usb))

    def test_says_when_the_mic_is_dead(self):
        with mock.patch.multiple(mic, on_dead=None, on_alive=None, _name="Headset", _dead_blocks=0):
            v = loop.VoiceLoop(mock.Mock())
            limit = int(mic.DEAD_SECONDS / mic.BLOCK)
            for _ in range(limit - 1):
                mic._check_alive(0.0)
            mic._check_alive(0.0005)                       # a quiet room isn't a dead mic
            v.ui.problem.assert_not_called()
            for _ in range(2):                             # dies, comes back, twice: one message
                for _ in range(limit * 2):
                    mic._check_alive(0.000015)
                v.ui.problem.assert_called_with("Your mic is silent.")
                mic._check_alive(0.0005)
                v.ui.problem.assert_called_with(None)
            self.assertEqual(v.ui.problem.call_count, 4)
            v.ui.notice.assert_called_once()
            self.assertIn("Headset", v.ui.notice.call_args.args[0])


class Loop(unittest.TestCase):
    """The real loop with a scripted microphone."""

    def run_loop(self, *heard):
        """`heard`: what Whisper returns each time, or an exception from the microphone."""
        spoken, asked = [], []
        script = list(heard) + ["Iris, shut down"]

        def record(**k):
            if isinstance(script[0], Exception):
                raise script.pop(0)
            return np.zeros(8000)

        class Speaker:
            def speak_stream(self, gen, interruptible=True, on_first_audio=None, cancelled=None):
                on_first_audio()
                spoken.append("".join(gen))

            def say(self, text, interruptible=True):
                spoken.append(text)

            def stop(self):
                pass

        with mock.patch.object(loop, "record_utterance", record), mock.patch("config.log"), \
             mock.patch.object(loop, "transcribe", lambda *_: script.pop(0)), \
             mock.patch.object(loop, "find_mic", return_value=True), mock.patch.object(loop, "calibrate"):
            v = loop.VoiceLoop(mock.Mock())
            v.whisper, v.session.brain, v.session.speaker = None, mock.Mock(last_said=[]), Speaker()
            v.session.brain.chat_stream = lambda c, **k: (asked.append(c), (x for x in ["Sure."]))[1]
            v.run()
        return asked, spoken, v

    def test_starts_ollama_before_loading_the_model(self):
        for local, works in ((True, True), (True, False), (False, True)):
            order = []
            with mock.patch.object(loop, "Brain") as brain, mock.patch.object(loop, "load_whisper"), \
                 mock.patch.object(loop, "Speaker"), mock.patch.object(loop, "calibrate"), \
                 mock.patch.object(loop.skills.timers, "restore"), \
                 mock.patch.object(loop.ollama, "uses_ollama", return_value=local), \
                 mock.patch.object(loop.ollama, "start", side_effect=lambda: order.append("ollama") or works):
                brain.return_value.warm_up.side_effect = lambda voice: order.append("model")
                v = loop.VoiceLoop(mock.Mock())
                v.setup()
            self.assertEqual(order, ["ollama", "model"] if local else ["model"])
            self.assertEqual(v.ui.notice.called, not works)       # told in plain words, and she still starts

    def test_mic_lost_and_restored(self):
        asked, _, v = self.run_loop("Iris, open Fortnite", loop.MicLost("unplugged"), "Iris, tell me a joke")
        self.assertEqual(asked, ["open Fortnite", "tell me a joke"])
        states = [c.args[0] for c in v.ui.state.call_args_list]
        self.assertIn("no mic", states)
        self.assertIn("idle", states[states.index("no mic"):])
        notices = [c.args[0] for c in v.ui.notice.call_args_list]
        self.assertEqual(len(notices), 2)
        self.assertIn("type to me", notices[0])

    def test_no_mic_at_startup(self):
        with mock.patch.object(loop, "Brain"), mock.patch.object(loop.ollama, "start", return_value=True), mock.patch.object(loop, "load_whisper"), mock.patch("config.log"), \
             mock.patch.object(loop, "Speaker"), mock.patch.object(loop.skills.timers, "restore"), \
             mock.patch.object(loop, "calibrate", side_effect=loop.MicLost("none")):
            v = loop.VoiceLoop(mock.Mock())
            v.setup()
        v.ui.notice.assert_called_once_with("No mic found, type to me instead.")
        self.assertTrue(v.session.ready.is_set())              # typing works
        self.assertEqual(v.ui.state.call_args.args[0], "no mic")

    def test_filler_is_not_answered(self):
        self.assertEqual(self.run_loop("Iris, open Fortnite", "Damn.")[0], ["open Fortnite"])

    def test_go_sleep(self):
        asked, _, v = self.run_loop("Iris, go sleep.", "Iris, tell me a joke", "Iris, wake up")
        self.assertEqual(asked, [])

    def test_quit_words_in_a_question(self):
        self.assertEqual(self.run_loop("Iris, how do I quit vim")[0], ["how do I quit vim"])

    def test_she_never_says_her_own_wake_word(self):
        for line in self.run_loop("Iris, go sleep.", "Iris, wake up")[1]:
            self.assertIsNone(loop.WAKE.search(line), line)
            self.assertIsNone(loop.WAKE_UP.search(line), line)


class RealVolumeRequests(SkillBase):
    """16 Dec: these reached the brain, which made up a success."""

    def test_handled_in_code(self):
        self.audio.ok = True
        self.assertEqual(skills.handle("Can we turn it down to about 50?"), "Volume's at 50 percent.")
        self.assertEqual(skills.handle("Can you turn down main system volume to 50%?"), "Volume's at 50 percent.")
        self.assertEqual(skills.handle("what's the volume up"), "It's at 50 percent.")
        self.assertIn("down", skills.handle("it's too loud"))
        self.assertIsNotNone(skills.handle("kill the music"))


class Opening(SkillBase):
    def setUp(self):
        super().setUp()
        from tools import apps
        self.opened = []
        for p in (mock.patch("tools.basic.open_website", lambda u: self.opened.append(u) or f"Opened {u}"),
                  mock.patch("tools.apps.open_app", lambda n: self.opened.append(n) or f"Opened {n}."),
                  mock.patch.dict(apps._apps, {a: ("file", a) for a in ("Fortnite", "Discord", "Google Chrome", "Rocket League", "Notepad")}, clear=True)):
            p.start()
            self.addCleanup(p.stop)
        apps._ready.set()

    def test_opens_what_he_means(self):
        for t, want in {"can you open YouTube": ["https://www.youtube.com"], "open Moodle, UCL Moodle": ["https://moodle.ucl.ac.uk"],
                        "iris open github on chrome": ["https://github.com"], "Uh, can you open up Fortnite?": ["Fortnite"],
                        "open rl": ["Rocket League"], "open spotify and discord": ["https://open.spotify.com", "Discord"],
                        "open arxiv.org": ["https://arxiv.org"]}.items():
            self.opened.clear()
            self.assertTrue((skills.handle(t) or "").startswith("Opening"), t)
            self.assertEqual(self.opened, want, t)

    def test_leaves_the_rest_to_the_brain(self):
        for t in ("open my mechanics problem sheet", "open the file about pulsars", "start explaining entropy", "open it",
                  "open discord and then message tom", "load of rubbish"):
            self.assertIsNone(skills.handle(t), t)
        self.assertEqual(self.opened, [])

    def test_google(self):
        for t in ("Search it up on Google, honey bun recipes", "google honey bun recipes", "search for honey bun recipes on google"):
            self.opened.clear()
            skills.handle(t)
            self.assertEqual(self.opened, ["https://www.google.com/search?q=honey+bun+recipes"], t)
        self.assertIsNone(skills.handle("search it up on google"))


class Speed(unittest.TestCase):
    @unittest.skipUnless(sys.platform == "win32", "Windows only")
    def test_windows_grants_full_speed(self):
        from speed import full_speed
        self.assertTrue(full_speed())


class Sums(SkillBase):
    def test_exact(self):
        for t, want in {"what's 17 times 24": "408.", "whats 15% of 80": "12.", "calculate (3+4)*2": "14.", "2^10": "1,024.",
                        "what is 10 divided by 4": "2.5.", "what's the square root of 144": "12.", "12 x 12": "144.",
                        "is 391 prime?": "No, 391 is 17 times 23.", "is 97 prime": "Yes, 97 is prime.", "what's 1,200 plus 34": "1,234."}.items():
            self.assertEqual(skills.handle(t), want, t)

    def test_the_rest_goes_to_the_brain(self):
        for t in ("what's 2 eV in joules", "3 body problem", "9 ** 9 ** 9", "1/0", "2026", "what is 5", "10 downing street",
                  "2-3 sentences on pulsars", "__import__('os')"):
            self.assertIsNone(skills.handle(t), t)


class MoreWordings(SkillBase):
    """Misses found by replay.py."""

    def test_handled(self):
        self.audio.ok = True
        self.assertIn("up", skills.handle("I can barely hear this, give me more sound"))
        self.assertEqual(skills.handle("increase volume to 80"), "Volume's at 80 percent.")
        with mock.patch.object(skills.usage, "answer", return_value="3 hours") as a:
            skills.handle("how many hours of rocket league did I rack up yesterday")
            a.assert_called_once_with("rocket league", "yesterday")
        with mock.patch.object(skills.remember.store, "add", return_value=True) as add:
            skills.handle("just so you know my mechanics exam moved to 12 May")
            self.assertEqual(add.call_args.args, ("His mechanics exam moved to 12 May", "event"))


class Undo(SkillBase):
    def test_takes_back_the_last_thing(self):
        self.audio.ok, self.audio.lvl = True, 40
        self.audio.apps["discord"] = 80
        skills.handle("set the volume to 90")
        self.assertIn("back at 40", skills.handle("undo that"))
        self.assertEqual(self.audio.lvl, 40)
        self.assertIn("nothing recent", skills.handle("undo that"))          # once only
        skills.handle("turn discord down")
        skills.handle("put it back")
        self.assertEqual(self.audio.apps["discord"], 80)
        skills.handle("mute")
        skills.handle("undo")
        self.assertFalse(self.audio.mute)
        skills.handle("set a timer for 5 minutes")
        skills.handle("undo that please")
        self.assertEqual(skills.timers.running(), [])
        skills.handle("remind me to call mum in an hour")
        self.assertIn("cancelled", skills.handle("undo that"))
        self.assertEqual(skills.timers.running(), [])

    def test_not_from_the_phone_or_much_later(self):
        self.audio.ok = True
        skills.handle("set the volume to 90")
        self.assertIn("from your phone", skills.handle("undo that", remote=True))
        with mock.patch.object(skills.undo.time, "time", return_value=skills.undo.time.time() + 999):
            self.assertIn("nothing recent", skills.handle("undo that"))
        self.assertEqual(self.audio.lvl, 90)


class TypedTimers(SkillBase):
    """26 Dec: "Hi, can u put a 30s timer" reached the brain, which said she couldn't."""

    def test_texting_style(self):
        for t, secs in {"Hi, can u put a 30s timer": 30, "set 5 min timer pls": 300, "gimme a 10m timer": 600,
                        "can u put a timer on for 2 mins": 120, "i need a 45 second timer": 45, "timer 90s": 90,
                        "can i have a timer for an hour": 3600, "let me know when half a minute has passed": 30,
                        "buzz me in 5 minutes": 300, "my pasta needs ten minutes, time it": 600, "set a timer for 1h 30m plz": 5400}.items():
            self.assertTrue((skills.handle(t) or "").startswith("Timer set for "), t)
            self.assertEqual(skills.timers.running()[0][1]["seconds"], secs, t)
            skills.handle("cancel the timer")
        self.audio.ok = True
        self.assertIn("percent", skills.handle("whats the vol"))
        self.assertIn("down", skills.handle("this is way too noisy, sort it out"))
        self.assertEqual(skills.handle("skip this rubbish song"), "Skipped.")
        for t in ("skip this lecture", "skip the gym", "skip this question"):
            self.assertIsNone(skills.handle(t), t)
        self.assertIsNone(skills.handle("put a book on hold"))


if __name__ == "__main__":
    unittest.main()
