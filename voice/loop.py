"""The voice conversation loop, separated from how it's displayed.
Any UI (terminal, overlay orb) passes an object with these methods:
    state(name)        "loading" | "idle" | "listening" | "thinking" | "speaking" | "asleep" | "no mic"
    heard(text, typed)   what he said or typed
    reply_start(typed)   Iris is about to answer
    reply_piece(text)    a streamed piece of her answer
    busy(on)             a request is running (it can be stopped)
    confirm(question)    she needs a yes or no; None when nothing is waiting
    notice(text)         something he should know, in plain words
    hint(text)           the same, but not worth opening a window for
    code(block)          code he asked for by voice: show it, don't say it
    problem(text)        something's broken (shown on the orb); None when it's working again
    log(msg)             status / latency lines
Requests themselves are answered in session.py, shared with the chat window.
"""
import os
import re
import threading
import time
from datetime import datetime

import config
import skills.briefing
import skills.timers
from brain import Brain, ollama
from session import Session
from speed import full_speed
from tools import confirm, window
from . import intent, mic
from .mic import SAMPLE_RATE, SILENCE_END, MicLost, calibrate, find_mic, record_utterance
from .stt import load_whisper, transcribe
from .tts import Speaker

FOLLOW_UP_SECONDS = float(os.getenv("IRIS_FOLLOW_UP", "5"))

# Whisper sometimes mishears the name - accept common variants.
WAKE = re.compile(r"\b(?:hey|hi|ok|okay|yo)?[\s,]*\b(iris|irus|iras|irish|eyeris|i ris)\b[\s,.!?]*",
                  re.IGNORECASE)
WAKE_UP = re.compile(r"\b(wake up|start listening)\b", re.IGNORECASE)


MIC_CHECK_SECONDS = 3            # how often to look for a microphone when there isn't one


class VoiceLoop:
    def __init__(self, ui):
        self.ui = ui
        self.asleep = False
        self.running = True
        self.mic = True
        self.told_dead = False
        mic.on_dead, mic.on_alive = self._mic_dead, self._mic_alive
        self.session = Session(ui, on_quit=self.quit, on_sleep=lambda on: self.set_asleep(on, announce=False),
                               rest=self.rest)

    # ---------- helpers ----------
    def quit(self):
        self.running = False

    def rest(self) -> str:
        """The state to show when nothing's happening."""
        return "asleep" if self.asleep else ("idle" if self.mic else "no mic")

    def _say(self, text):
        s = self.session
        self.ui.state("speaking")
        self.ui.reply_start()
        self.ui.reply_piece(text)
        s.speaker.say(text, interruptible=False)
        s.last_reply, s.spoke_until = text, time.time()

    def _ring(self, text):
        """A timer finished (runs on the timer's thread). Beep, then say it, even if she's asleep."""
        config.log(f"[timer] {text}")
        skills.timers._beep()
        self._say(text)
        self.ui.state(self.rest())

    def set_asleep(self, asleep: bool, announce=True):
        self.asleep = asleep
        if announce:
            self._say("Going quiet. Wake me when you need me." if asleep else "I'm back.")
        self.ui.state(self.rest())

    # ---------- good morning ----------
    def _briefing_due(self, now, idle: float) -> bool:
        """Once a day, when he first sits down in the morning. Never over a game or film, or while she's asleep."""
        from chat_window import load_settings
        return (config.BRIEFING and 5 <= now.hour < 12 and idle < 60 and not self.asleep and not self.session.current
                and not window.full_screen() and load_settings().get("briefed") != f"{now:%Y-%m-%d}")

    def _watch_for_morning(self):
        from chat_window import save_settings
        from memory.activity import _idle_seconds
        while self.running:
            try:
                now = datetime.now()
                if self._briefing_due(now, _idle_seconds()):
                    save_settings(briefed=f"{now:%Y-%m-%d}")
                    self._say(skills.briefing.build(now))
                    self.ui.state(self.rest())
            except Exception as e:
                config.log(f"[briefing] {type(e).__name__}: {e}")
            time.sleep(30)

    # ---------- startup ----------
    def setup(self):
        s = self.session
        if not full_speed():
            self.ui.log("[speed] Windows wouldn't give full speed; replies may start late")
        self.ui.state("loading")
        self.ui.log("Loading...")
        starting = threading.Thread(target=self._start_ollama, daemon=True)
        starting.start()                          # while the speech models load, so it costs no extra time
        s.brain = Brain()
        self.whisper = load_whisper()
        s.speaker = Speaker()
        self.ui.log("Loading brain onto GPU...")
        starting.join()
        s.brain.warm_up(voice=True)
        self.ui.log("Calibrating mic - stay quiet for a second...")
        try:
            self.ui.log(f"[mic] using {calibrate()}")
        except MicLost as e:
            self.mic = False
            self.ui.log(f"[mic] none found: {e}")
        skills.timers.on_ring = self._ring
        s.ready.set()                             # typed messages can run from here on
        if self.mic:
            self._say("I'm online.")              # never her own name: the mic would hear it and wake her
        else:
            self.ui.state("no mic")
            self.ui.notice("No mic found, type to me instead.")
        skills.timers.restore()                   # timers from before a restart; says any she missed
        self.ui.state(self.rest())
        self.ui.log('Listening. Say "Iris, ..."')
        threading.Thread(target=self._watch_for_morning, daemon=True, name="iris-morning").start()

    def _start_ollama(self):
        """She can't think without it. Skipped if every model is hosted."""
        if ollama.uses_ollama() and not ollama.start():
            self.ui.problem("Ollama couldn't be started.")
            self.ui.notice("I couldn't start Ollama, so I can't answer much yet. Try opening it from the Start menu.")

    # ---------- microphone comes and goes ----------
    def _mic_dead(self, name):
        """The mic is there but sends nothing at all. Without this she just seems to ignore him."""
        self.ui.log(f"[mic] no sound at all from {name}")
        self.ui.problem("Your mic is silent.")
        if not self.told_dead:                    # once is enough; after that the orb shows it
            self.told_dead = True
            self.ui.notice(f"I'm getting no sound at all from your mic, {name}. Is it switched on and not muted?")

    def _mic_alive(self):
        self.ui.log("[mic] sound is back")
        self.ui.problem(None)

    def _wait_for_mic(self):
        """No mic: typing still works. Come back here until one turns up."""
        while self.running:
            if find_mic():
                try:
                    calibrate()
                except MicLost:
                    pass
                else:
                    self.mic = True
                    self.ui.log("[mic] found")
                    self.ui.notice("Mic's back. I'm listening again.")
                    self.ui.state(self.rest())
                    return
            time.sleep(MIC_CHECK_SECONDS)

    # ---------- main loop ----------
    def run(self):
        self.follow_up, self.prefix = False, None
        while self.running:
            if not self.mic:
                self._wait_for_mic()
                continue
            try:
                self._listen_once()
            except MicLost as e:
                self.mic, self.follow_up, self.prefix = False, False, None
                self.ui.log(f"[mic] lost: {e}")
                self.ui.state(self.rest())
                self.ui.notice("I've lost the mic. You can type to me until it's back.")

    def _listen_once(self):
        s = self.session
        follow_up, prefix = self.follow_up, self.prefix
        self.follow_up, self.prefix = False, None
        if not s.current:
            self.ui.state("listening" if (follow_up or prefix) and not self.asleep else self.rest())
        audio = record_utterance(start_timeout=FOLLOW_UP_SECONDS if follow_up and not prefix else None,
                                 prefix=prefix)
        t_heard = time.time()
        text = transcribe(self.whisper, audio)
        if not text or not self.running:
            return

        gap = 0 if prefix else t_heard - len(audio) / SAMPLE_RATE - s.spoke_until
        if intent.is_echo(text, s.last_reply, gap):
            self.ui.log(f"[ignored] her own voice: {text!r}")
            return
        # reading a typed reply aloud: the mic hears all of it, so only his "Iris, ..." counts
        if (s.speaking or gap < 0) and not prefix and not WAKE.search(text):
            return

        # --- is this meant for Iris? ---
        if follow_up or prefix:
            if not self.asleep and not WAKE.search(text) and not confirm.pending() \
                    and intent.is_filler(text, s.last_reply):
                self.ui.log(f"[ignored] filler: {text!r}")
                return
            command = WAKE.sub("", text, count=1).strip(" ,.!?") if WAKE.match(text) else text
        else:
            m = WAKE.search(text)
            if not m:
                return
            command = (text[:m.start()] + " " + text[m.end():]).strip(" ,.!?")

        if self.asleep:
            if WAKE_UP.search(text):
                self.ui.heard(text)
                self.set_asleep(False)
            return

        if not command:                       # just "Iris" -> ask what he wants
            self._say("Yes?")
            self.ui.state("listening")
            command = transcribe(self.whisper, record_utterance(start_timeout=6))
            command = WAKE.sub(" ", command).strip(" ,.!?")
            if not command:
                return

        # --- think and speak (streamed) ---
        t_ask = time.time()
        first_sound, first_token = {}, {}
        captured = s.run(command, on_first_audio=lambda: first_sound.setdefault("t", time.time()),
                         first_piece=lambda: first_token.setdefault("t", time.time()))
        now = time.time()
        self.ui.log(f"[latency] pause {SILENCE_END:.1f}s | speech-to-text {t_ask - t_heard:.2f}s | "
                    f"brain first word {first_token.get('t', now) - t_ask:.2f}s | "
                    f"she started talking {first_sound.get('t', now) - t_heard + SILENCE_END:.2f}s after you stopped")
        if captured:                          # you talked over her
            self.ui.log("(interrupted)")
            self.prefix = captured
        self.follow_up = not self.asleep
