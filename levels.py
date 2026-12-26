"""How loud he and she are right now, for the orb. The audio threads only store a value; the UI reads it whenever it
draws. Nothing queues up and nobody waits, so a slow screen can never hold up sound."""
import time

import numpy as np

STEP = 0.02                        # seconds per point of her voice's outline
_mic = (0.0, 0.0)                  # (level, when)
_voice = None                      # (outline, when it started)


def heard(rms: float, threshold: float):
    """Called for each mic block. The threshold is where speech starts, so background noise stays near zero."""
    global _mic
    _mic = (min(max(rms / max(threshold, 1e-6) - .6, 0) / 6, 1) ** .6, time.monotonic())


def outline(audio, rate: int) -> np.ndarray:
    a = np.asarray(audio, dtype=np.float32)
    if a.dtype.kind == "f" and np.abs(a).max(initial=0) > 2:       # 16-bit samples
        a = a / 32768
    n = max(int(rate * STEP), 1)
    a = a[:len(a) // n * n].reshape(-1, n)
    loud = np.sqrt((a ** 2).mean(1)) if len(a) else np.zeros(1, np.float32)
    return np.clip(loud / max(float(np.percentile(loud, 95)), .01), 0, 1)


def speaking(audio, rate: int):
    """Called just after a sentence starts playing."""
    global _voice
    started = time.monotonic()
    _voice = (outline(audio, rate), started)


def silent():
    global _voice
    _voice = None


def current(state: str) -> float:
    if state == "speaking":
        v = _voice
        i = int((time.monotonic() - v[1]) / STEP) if v else -1
        return float(v[0][i]) if v and 0 <= i < len(v[0]) else 0.0
    if state == "listening":
        level, when = _mic
        return level if time.monotonic() - when < .3 else 0.0
    return 0.0
