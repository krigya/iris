"""The voice conversation loop, separated from how it's displayed.
Any UI (terminal, overlay orb) passes an object with these methods:
    state(name)        "loading" | "idle" | "listening" | "thinking" | "speaking" | "asleep"
    heard(text)        what he said
    reply_start()      Iris is about to answer
    reply_piece(text)  a streamed piece of her answer
    log(msg)           status / latency lines
"""
import os
import re
import time

import anthropic

import config
import skills.timers
from brain import Brain
from . import intent
from .mic import SAMPLE_RATE, SILENCE_END, calibrate, record_utterance
from .stt import load_whisper, transcribe
from .tts import Speaker

FOLLOW_UP_SECONDS = float(os.getenv("IRIS_FOLLOW_UP", "5"))

# Whisper sometimes mishears the name - accept common variants.
WAKE = re.compile(r"\b(?:hey|hi|ok|okay|yo)?[\s,]*\b(iris|irus|iras|irish|eyeris|i ris)\b[\s,.!?]*",
                  re.IGNORECASE)
WAKE_UP = re.compile(r"\b(wake up|start listening)\b", re.IGNORECASE)


class VoiceLoop:
    def __init__(self, ui):
        self.ui = ui
        self.asleep = False
        self.running = True
        self.last_reply, self.spoke_until = "", 0.0      # to recognise her own voice in the mic

    # ---------- helpers ----------
    def _say(self, text):
        self.ui.state("speaking")
        self.ui.reply_start()
        self.ui.reply_piece(text)
        self.speaker.say(text, interruptible=False)
        self.last_reply, self.spoke_until = text, time.time()

    def _ring(self, text):
        """A timer finished (runs on the timer's thread). Beep, then say it, even if she's asleep."""
        config.log(f"[timer] {text}")
        skills.timers._beep()
        self._say(text)
        self.ui.state("asleep" if self.asleep else "idle")

    def set_asleep(self, asleep: bool, announce=True):
        self.asleep = asleep
        if announce:
            self._say("Going quiet. Wake me when you need me." if asleep else "I'm back.")
        self.ui.state("asleep" if asleep else "idle")

    # ---------- startup ----------
    def setup(self):
        self.ui.state("loading")
        self.ui.log("Loading...")
        self.iris = Brain()
        self.whisper = load_whisper()
        self.speaker = Speaker()
        self.ui.log("Loading brain onto GPU...")
        self.iris.warm_up(voice=True)
        self.ui.log("Calibrating mic - stay quiet for a second...")
        calibrate()
        skills.timers.on_ring = self._ring
        self._say("I'm online.")           # never her own name: the mic would hear it and wake her
        skills.timers.restore()                   # timers from before a restart; says any she missed
        self.ui.state("idle")
        self.ui.log('Listening. Say "Iris, ..."')

    # ---------- main loop ----------
    def run(self):
        follow_up, prefix = False, None
        while self.running:
            self.ui.state("asleep" if self.asleep else ("listening" if follow_up or prefix else "idle"))
            audio = record_utterance(start_timeout=FOLLOW_UP_SECONDS if follow_up and not prefix else None,
                                     prefix=prefix)
            interrupting, prefix = prefix is not None, None
            t_heard = time.time()
            text = transcribe(self.whisper, audio)
            if not text:
                follow_up = False
                continue

            gap = 0 if interrupting else t_heard - len(audio) / SAMPLE_RATE - self.spoke_until
            if intent.is_echo(text, self.last_reply, gap):
                self.ui.log(f"[ignored] her own voice: {text!r}")
                continue

            # --- is this meant for Iris? ---
            if follow_up:
                if not self.asleep and not WAKE.search(text) and intent.is_filler(text, self.last_reply):
                    self.ui.log(f"[ignored] filler: {text!r}")
                    follow_up = False
                    continue
                command = WAKE.sub("", text, count=1).strip(" ,.!?") if WAKE.match(text) else text
            else:
                m = WAKE.search(text)
                if not m:
                    continue
                command = (text[:m.start()] + " " + text[m.end():]).strip(" ,.!?")
            follow_up = False

            if self.asleep:
                if WAKE_UP.search(text):
                    self.ui.heard(text)
                    self.set_asleep(False)
                continue
            self.ui.heard(text)

            if not command:                       # just "Iris" -> ask what he wants
                self._say("Yes?")
                self.ui.state("listening")
                command = transcribe(self.whisper, record_utterance(start_timeout=6))
                if not command:
                    continue
                self.ui.heard(command)
                command = WAKE.sub(" ", command).strip(" ,.!?")

            if intent.wants_quit(command):
                self._say("Powering down.")
                self.running = False
                break
            if intent.wants_sleep(command):
                self.set_asleep(True)
                continue

            # --- think and speak (streamed) ---
            self.ui.state("thinking")
            self.ui.reply_start()
            t_ask = time.time()
            first_sound, first_token, pieces = {}, {}, []

            def tokens():
                gen = self.iris.chat_stream(command, voice=True)
                try:
                    for piece in gen:
                        first_token.setdefault("t", time.time())
                        pieces.append(piece)
                        self.ui.reply_piece(piece)
                        yield piece
                except anthropic.APIError as e:
                    msg = f"Error talking to the brain: {e}"
                    self.ui.reply_piece(msg)
                    yield msg
                finally:
                    gen.close()

            def started_talking():
                first_sound.setdefault("t", time.time())
                self.ui.state("speaking")

            captured = self.speaker.speak_stream(tokens(), on_first_audio=started_talking)
            now = time.time()
            self.last_reply, self.spoke_until = "".join(pieces), now
            self.ui.log(f"[latency] pause {SILENCE_END:.1f}s | speech-to-text {t_ask - t_heard:.2f}s | "
                        f"brain first word {first_token.get('t', now) - t_ask:.2f}s | "
                        f"she started talking {first_sound.get('t', now) - t_heard + SILENCE_END:.2f}s after you stopped")
            if captured:                          # you talked over her
                self.ui.log("(interrupted)")
                prefix = captured
            follow_up = True
