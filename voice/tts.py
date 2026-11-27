"""Text-to-speech. Piper voice if downloaded, else Windows' built-in voice."""
import os
import re

import numpy as np
import sounddevice as sd

import config
from .mic import wait_for_barge_in

VOICE_NAME = os.getenv("IRIS_VOICE", "en_GB-jenny_dioco-medium")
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
            print(f"[tts] {VOICE_NAME} not found in voices/, using Windows voice")

    def say(self, text: str, interruptible: bool = True):
        """Speak text. Returns captured audio blocks if you interrupted, else None."""
        text = clean_for_speech(text)
        if not text:
            return None
        if not self.piper:
            self.engine.say(text)
            self.engine.runAndWait()
            return None

        chunks = list(self.piper.synthesize(text))
        audio = np.concatenate([c.audio_float_array for c in chunks])
        rate = chunks[0].sample_rate
        sd.play(audio, rate)
        if interruptible:
            captured = wait_for_barge_in(len(audio) / rate)
            if captured:
                sd.stop()
                return captured
        sd.wait()
        return None
