"""Microphone recording + speech-to-text (faster-whisper)."""
import os
import sys
import glob
import time

import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
BLOCK = 0.1               # seconds per audio block
SILENCE_END = 1.0         # stop after this much silence once you've spoken
MAX_SECONDS = 20
WHISPER_MODEL = os.getenv("IRIS_WHISPER_MODEL", "small.en")


def _add_cuda_dlls():
    """On Windows, point Python at the CUDA DLLs installed via pip (nvidia-* packages)."""
    if sys.platform != "win32":
        return
    for path in sys.path:
        for bin_dir in glob.glob(os.path.join(path, "nvidia", "*", "bin")):
            os.add_dll_directory(bin_dir)
            os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]


def load_whisper():
    from faster_whisper import WhisperModel
    _add_cuda_dlls()
    try:
        model = WhisperModel(WHISPER_MODEL, device="cuda", compute_type="float16")
        list(model.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32))[0])  # warm-up test
        print(f"[stt] whisper '{WHISPER_MODEL}' on GPU")
    except Exception as e:
        print(f"[stt] GPU failed ({e.__class__.__name__}), using CPU")
        model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    return model


def record_until_silence() -> np.ndarray:
    """Record from the default mic until you stop talking."""
    frames = int(SAMPLE_RATE * BLOCK)
    chunks, started, silent_for = [], False, 0.0

    with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32") as stream:
        # measure background noise for 0.3 s
        noise = np.mean([np.sqrt(np.mean(stream.read(frames)[0] ** 2)) for _ in range(3)])
        threshold = max(noise * 3, 0.01)
        t0 = time.time()

        while time.time() - t0 < MAX_SECONDS:
            block = stream.read(frames)[0][:, 0]
            loud = np.sqrt(np.mean(block ** 2)) > threshold
            if loud:
                started, silent_for = True, 0.0
            elif started:
                silent_for += BLOCK
            if started:
                chunks.append(block)
                if silent_for >= SILENCE_END:
                    break
            elif time.time() - t0 > 6:      # never started talking
                break

    return np.concatenate(chunks) if chunks else np.zeros(0, dtype=np.float32)


def transcribe(model, audio: np.ndarray) -> str:
    if audio.size < SAMPLE_RATE * 0.3:
        return ""
    segments, _ = model.transcribe(audio, language="en", beam_size=1, vad_filter=True)
    return " ".join(s.text.strip() for s in segments).strip()
