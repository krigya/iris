"""Text-to-speech.
Engine priority: Kokoro (natural) > Piper > Windows voice.
speak_stream() starts talking on the first sentence while the rest is still being written,
and says a quick filler ("Sure.") if the real answer takes more than a moment."""
import os
import queue
import random
import re
import threading
import time

import numpy as np
import sounddevice as sd

import config
import levels
from .mic import AUDIO_LOCK as _PLAY_LOCK, wait_for_barge_in
from .speech_text import speakable

VOICES_DIR = config.ROOT / "voices"
KOKORO_MODEL = VOICES_DIR / "kokoro-v1.0.int8.onnx"
KOKORO_VOICES = VOICES_DIR / "voices-v1.0.bin"
KOKORO_VOICE = os.getenv("IRIS_KOKORO_VOICE", "af_heart")
KOKORO_SPEED = float(os.getenv("IRIS_SPEED", "1.05"))
PIPER_VOICE = os.getenv("IRIS_VOICE", "en_US-amy-medium")

FILLER_DELAY = float(os.getenv("IRIS_FILLER_DELAY", "1.5"))   # seconds of silence before a filler
FILLERS = ["Sure.", "Mm, one sec.", "Okay.", "Right, let me think.", "Good question."]

_SENTENCE_END = re.compile(r"[.!?;]\s+")   # needs a space after, so 0.57 isn't split


def sentences(token_stream):
    """Turn a stream of text pieces into speakable sentences. First chunk is short so she starts fast."""
    buf, in_think, first = "", False, True
    for piece in token_stream:
        buf += piece
        if "<think>" in buf:
            in_think = True
        if in_think:
            if "</think>" not in buf:
                continue
            buf = buf.split("</think>", 1)[1]
            in_think = False
        if buf.endswith("\n") and buf.strip():        # line break = speak what we have
            yield buf.strip()
            buf, first = "", False
            continue
        while True:
            min_len = 12 if first else 40
            cut = next((m.end() for m in _SENTENCE_END.finditer(buf) if m.end() >= min_len), None)
            if cut is None and len(buf) > 250:       # very long sentence - break at a comma
                cut = buf.rfind(", ", 0, 250) + 2 or None
            if not cut:
                break
            yield buf[:cut].strip()
            buf, first = buf[cut:], False
    if buf.strip() and not in_think:
        yield buf.strip()



class Speaker:
    def __init__(self):
        self.kokoro = self.piper = self.engine = None
        if KOKORO_MODEL.exists() and KOKORO_VOICES.exists():
            from kokoro_onnx import Kokoro
            self.kokoro = Kokoro(str(KOKORO_MODEL), str(KOKORO_VOICES))
            print(f"[tts] Kokoro voice: {KOKORO_VOICE}")
        elif (VOICES_DIR / f"{PIPER_VOICE}.onnx").exists():
            from piper import PiperVoice
            self.piper = PiperVoice.load(str(VOICES_DIR / f"{PIPER_VOICE}.onnx"))
            print(f"[tts] Piper voice: {PIPER_VOICE}")
        else:
            import pyttsx3
            self.engine = pyttsx3.init()
            print("[tts] no voice files found, using Windows voice")
        # pre-make filler audio so it plays instantly
        self.fillers = [self._synth(f) for f in FILLERS] if not self.engine else []

    def _synth(self, text):
        text = speakable(text)
        if not text:
            return None, None
        if self.kokoro:
            audio, rate = self.kokoro.create(text, voice=KOKORO_VOICE, speed=KOKORO_SPEED, lang="en-us")
            return audio, rate
        chunks = list(self.piper.synthesize(text))
        if not chunks:
            return None, None
        return np.concatenate([c.audio_float_array for c in chunks]), chunks[0].sample_rate

    def stop(self):
        """Silence her now (from any thread)."""
        try:
            sd.stop()
        except Exception:
            pass

    def _play(self, audio, rate, interruptible, cancelled=lambda: False):
        with _PLAY_LOCK:                      # a timer ringing mid-reply waits its turn instead of cutting her off
            if cancelled():
                return None
            try:
                sd.play(audio, rate)
            except sd.PortAudioError as e:    # no speakers: the text still shows
                config.log(f"[tts] can't play sound: {e}")
                return None
            levels.speaking(audio, rate)          # for the orb; the sound is already playing
            try:
                if interruptible:
                    captured = wait_for_barge_in(len(audio) / rate, cancelled)
                    if captured:
                        sd.stop()
                        return captured
                if cancelled():
                    sd.stop()
                sd.wait()
                return None
            finally:
                levels.silent()

    def say(self, text: str, interruptible: bool = True):
        """Speak a complete piece of text. Returns captured audio if you interrupted."""
        return self.speak_stream(iter([text]), interruptible, filler=False)

    def speak_stream(self, token_stream, interruptible=True, on_first_audio=None, filler=True,
                     cancelled=lambda: False):
        """Speak text as it streams in. Returns captured audio if you interrupted, else None."""
        if self.engine:                               # Windows voice can't stream
            text = speakable("".join(token_stream))
            if text:
                self.engine.say(text)
                self.engine.runAndWait()
            return None

        q, stop = queue.Queue(maxsize=4), threading.Event()

        def producer():
            gen = sentences(token_stream)
            try:
                for sentence in gen:
                    if stop.is_set():
                        break
                    audio, rate = self._synth(sentence)
                    if audio is not None:
                        q.put((audio, rate))
            except Exception as e:
                import traceback
                config.log(f"[tts] error: {e}\n{traceback.format_exc()}")
            finally:
                gen.close()
                if hasattr(token_stream, "close"):
                    token_stream.close()          # stops the brain if she was interrupted
                q.put(None)

        threading.Thread(target=producer, daemon=True).start()

        first, filled = True, not (filler and self.fillers)
        fill_at = time.time() + FILLER_DELAY
        while True:
            if cancelled():
                stop.set()
                while q.get() is not None:
                    pass
                return None
            try:
                item = q.get(timeout=0.1 if filled else min(0.1, max(fill_at - time.time(), 0.001)))
            except queue.Empty:                   # answer is slow - acknowledge first
                if filled or time.time() < fill_at:
                    continue
                filled = True
                if on_first_audio:
                    on_first_audio()
                self._play(*random.choice(self.fillers), interruptible=False, cancelled=cancelled)
                continue
            filled = True
            if item is None:
                return None
            if first and on_first_audio:
                on_first_audio()
            first = False
            captured = self._play(*item, interruptible, cancelled)
            if captured:
                stop.set()
                while q.get() is not None:        # let the producer finish cleanly
                    pass
                return captured
