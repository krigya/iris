"""Microphone: calibration, recording utterances, and detecting interruptions."""
import os
import time

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
BLOCK = 0.1                                   # seconds per block
FRAMES = int(SAMPLE_RATE * BLOCK)
SILENCE_END = float(os.getenv("IRIS_SILENCE_END", "0.7"))   # pause length that ends an utterance
MAX_SECONDS = 20
MIN_THRESHOLD = float(os.getenv("IRIS_MIC_THRESHOLD", "0.008"))
# Interrupting Iris: needs this many 0.1 s blocks of speech, this many times louder than background.
BARGE_IN = os.getenv("IRIS_BARGE_IN", "1") != "0"                   # IRIS_BARGE_IN=0 turns interrupting off
BARGE_IN_BLOCKS = int(os.getenv("IRIS_BARGE_IN_BLOCKS", "5"))        # 0.5 s - typing/coughs don't count
BARGE_IN_FACTOR = float(os.getenv("IRIS_BARGE_IN_FACTOR", "2.0"))

_threshold = MIN_THRESHOLD


def _rms(block):
    return float(np.sqrt(np.mean(block ** 2)))


def calibrate(seconds: float = 1.0):
    """Measure background noise so 'loud' means 'you're talking'. Stay quiet while it runs."""
    global _threshold
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as s:
        levels = [_rms(s.read(FRAMES)[0]) for _ in range(int(seconds / BLOCK))]
    _threshold = max(np.median(levels) * 3, MIN_THRESHOLD)
    print(f"[mic] threshold {_threshold:.4f}")


def is_loud(block) -> bool:
    return _rms(block) > _threshold


def record_utterance(start_timeout: float | None = None, prefix: list | None = None) -> np.ndarray:
    """Record one utterance. start_timeout=None waits forever for you to start talking.
    prefix = audio blocks already captured (e.g. from an interruption)."""
    chunks = list(prefix or [])
    started, silent_for = bool(chunks), 0.0
    t0 = time.time()

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as s:
        while True:
            block = s.read(FRAMES)[0][:, 0]
            if is_loud(block):
                if not started:
                    started, t0 = True, time.time()
                silent_for = 0.0
            elif started:
                silent_for += BLOCK

            if started:
                chunks.append(block)
                if silent_for >= SILENCE_END or time.time() - t0 > MAX_SECONDS:
                    break
            elif start_timeout is not None and time.time() - t0 > start_timeout:
                break

    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def wait_for_barge_in(duration: float):
    """While Iris speaks for `duration` seconds, watch the mic.
    Returns captured speech blocks if you interrupted, else None."""
    if not BARGE_IN:
        time.sleep(duration)
        return None
    loud_run, captured = 0, []
    end = time.time() + duration
    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as s:
        while time.time() < end:
            block = s.read(FRAMES)[0][:, 0]
            if _rms(block) > _threshold * BARGE_IN_FACTOR:
                loud_run += 1
                captured.append(block)
                if loud_run >= BARGE_IN_BLOCKS:
                    return captured
            else:
                loud_run, captured = 0, []
    return None
