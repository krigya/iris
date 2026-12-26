"""Microphone: calibration, recording utterances, and detecting interruptions."""
import os
import threading
import time
from contextlib import contextmanager

import numpy as np
import sounddevice as sd

import levels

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
AUDIO_LOCK = threading.RLock()               # held while she plays a sentence


class MicLost(Exception):
    """No working microphone (none plugged in, or it was just unplugged)."""


@contextmanager
def _open_mic():
    try:
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as s:
            yield s
    except (sd.PortAudioError, ValueError) as e:
        raise MicLost(str(e)) from e


def _read(s):
    """One block. A mic that's been unplugged can go silent instead of failing, so don't wait for ever."""
    end = time.time() + 2
    while s.read_available < FRAMES:
        if time.time() > end:
            raise MicLost("the microphone stopped sending sound")
        time.sleep(0.005)
    block = s.read(FRAMES)[0]
    levels.heard(_rms(block), _threshold)            # for the orb
    return block


def find_mic() -> bool:
    """Look for a microphone again. Windows' device list is only read when PortAudio starts, so restart it
    (between sentences: it would cut her off)."""
    with AUDIO_LOCK:
        try:
            sd._terminate()
            sd._initialize()
            sd.query_devices(kind="input")
            return True
        except Exception:
            return False


def _rms(block):
    return float(np.sqrt(np.mean(block ** 2)))


def calibrate(seconds: float = 1.0):
    """Measure background noise so 'loud' means 'you're talking'. Stay quiet while it runs."""
    global _threshold
    with _open_mic() as s:
        levels = [_rms(_read(s)) for _ in range(int(seconds / BLOCK))]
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

    with _open_mic() as s:
        while True:
            block = _read(s)[:, 0]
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


def _wait(until: float, stop):
    while time.time() < until and not stop():
        time.sleep(0.02)


def wait_for_barge_in(duration: float, stop=lambda: False):
    """While Iris speaks for `duration` seconds, watch the mic.
    Returns captured speech blocks if you interrupted, else None."""
    if not BARGE_IN:
        _wait(time.time() + duration, stop)
        return None
    loud_run, captured = 0, []
    end = time.time() + duration
    try:
        with _open_mic() as s:
            while time.time() < end and not stop():
                block = _read(s)[:, 0]
                if _rms(block) > _threshold * BARGE_IN_FACTOR:
                    loud_run += 1
                    captured.append(block)
                    if loud_run >= BARGE_IN_BLOCKS:
                        return captured
                else:
                    loud_run, captured = 0, []
    except MicLost:                                  # keep talking; the listening loop deals with the mic
        _wait(end, stop)
    return None
