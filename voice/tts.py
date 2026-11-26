"""Text-to-speech. Uses Piper if a voice is downloaded, else falls back to Windows' built-in voice."""
import os
import re
from pathlib import Path

import numpy as np
import sounddevice as sd

import config

VOICE_NAME = os.getenv("IRIS_VOICE", "en_GB-alan-medium")
VOICE_PATH = config.ROOT / "voices" / f"{VOICE_NAME}.onnx"


def clean_for_speech(text: str) -> str:
    text = re.sub(r"[*_`#>\[\]]", "", text)          # strip markdown
    text = re.sub(r"https?://\S+", "a link", text)
    return text.strip()


class Speaker:
    def __init__(self):
        self.piper = None
        if VOICE_PATH.exists():
            from piper import PiperVoice
            self.piper = PiperVoice.load(str(VOICE_PATH))
            print(f"[tts] Piper voice: {VOICE_NAME}")
        else:
            import pyttsx3
            self.engine = pyttsx3.init()
            print("[tts] Piper voice not found, using Windows voice")

    def say(self, text: str):
        text = clean_for_speech(text)
        if not text:
            return
        if self.piper:
            chunks = list(self.piper.synthesize(text))
            audio = np.concatenate([c.audio_float_array for c in chunks])
            sd.play(audio, chunks[0].sample_rate)
            sd.wait()
        else:
            self.engine.say(text)
            self.engine.runAndWait()
