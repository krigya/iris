"""Sleep, quit, filler and echo tests, using things Whisper really heard. No mic or GPU needed:
    python -m unittest tests.test_voice -v"""
import unittest
from unittest import mock

import numpy as np

import skills
from tests.test_skills import Base as SkillBase
from voice import intent, loop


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


class Loop(unittest.TestCase):
    """The real loop with a scripted microphone."""

    def run_loop(self, *heard):
        spoken, asked = [], []
        with mock.patch.object(loop, "record_utterance", lambda **k: np.zeros(8000)), \
             mock.patch.object(loop, "transcribe", lambda *_: script.pop(0)):
            script = list(heard) + ["Iris, shut down"]
            v = loop.VoiceLoop(mock.Mock())
            v.whisper, v.iris, v.speaker = None, mock.Mock(), mock.Mock()
            v.iris.chat_stream = lambda c, voice: (asked.append(c), (x for x in ["Sure."]))[1]
            v.speaker.speak_stream = lambda gen, on_first_audio: (spoken.append("".join(gen)), None)[1]
            v.speaker.say = lambda t, interruptible: spoken.append(t)
            v.run()
        return asked, spoken, v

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


if __name__ == "__main__":
    unittest.main()
