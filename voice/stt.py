"""Speech-to-text with faster-whisper (GPU if available)."""
import os
import sys
import glob

import numpy as np

from .mic import SAMPLE_RATE

WHISPER_MODEL = os.getenv("IRIS_WHISPER_MODEL", "small.en")
# "cpu" keeps the GPU free for the brain (sharing it cost ~2 s per reply). "cuda" = GPU.
WHISPER_DEVICE = os.getenv("IRIS_WHISPER_DEVICE", "cpu")

# int8_float16: same words, same speed, 1.1 GB of GPU memory instead of 2.35 (measured 26 Dec 2026)
WHISPER_PRECISION = os.getenv("IRIS_WHISPER_PRECISION", "int8_float16")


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
    if WHISPER_DEVICE == "cpu":
        model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8",
                             cpu_threads=max(4, (os.cpu_count() or 8) // 2))
        print(f"[stt] whisper '{WHISPER_MODEL}' on CPU")
        return model
    _add_cuda_dlls()
    try:
        model = WhisperModel(WHISPER_MODEL, device="cuda", compute_type=WHISPER_PRECISION)
        list(model.transcribe(np.zeros(SAMPLE_RATE, dtype=np.float32))[0])  # warm-up test
        print(f"[stt] whisper '{WHISPER_MODEL}' on GPU")
    except Exception as e:
        print(f"[stt] GPU failed ({e.__class__.__name__}), using CPU")
        model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
    return model


def transcribe(model, audio: np.ndarray) -> str:
    if audio.size < SAMPLE_RATE * 0.3:
        return ""
    segments, _ = model.transcribe(
        audio, language="en", beam_size=1, vad_filter=True,
        initial_prompt="Iris, Agastya, UCL.",   # helps whisper spell names right
    )
    return " ".join(s.text.strip() for s in segments).strip()
