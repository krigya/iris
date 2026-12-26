"""Free the GPU when Iris quits.

OLLAMA_KEEP_ALIVE=-1 keeps the model in VRAM forever (good for speed), so quitting Iris
would otherwise leave ~6-10 GB of the 5070 Ti in use until Ollama itself is closed.
Same effect as `ollama stop <model>`: a request with keep_alive=0 unloads it immediately."""
import json
import os
import shutil
import subprocess
import time
import urllib.request

import config
import models


def _local_slots() -> list:
    return [s for s in map(models.slot, ("fast", "smart", "code", "vision")) if s.local]


def _ollama_host() -> str | None:
    """The Ollama server, or None if every slot is a hosted API."""
    if os.getenv("OLLAMA_HOST_URL"):
        return os.getenv("OLLAMA_HOST_URL").rstrip("/")
    return next((s.base_url.rstrip("/") for s in _local_slots()), None)


def _local_models() -> list[str]:
    return list(dict.fromkeys(s.model for s in _local_slots()))


def uses_ollama() -> bool:
    return bool(_local_slots())


def reachable(timeout: float = 1.0) -> bool:
    try:
        urllib.request.urlopen((_ollama_host() or models.OLLAMA_URL) + "/api/version", timeout=timeout).read()
        return True
    except Exception:
        return False


def loaded(model: str) -> bool:
    """Is it in GPU memory already? If not, the first reply has to wait for it."""
    try:
        with urllib.request.urlopen((_ollama_host() or models.OLLAMA_URL) + "/api/ps", timeout=1) as r:
            return any(model in (m.get("model"), m.get("name")) for m in json.load(r).get("models") or [])
    except Exception:
        return False


# How Iris starts Ollama. Compressing the chat history (q8_0) halves what it takes on the GPU with no loss measured,
# which pays for twice the context.
SETTINGS = {"OLLAMA_CONTEXT_LENGTH": os.getenv("IRIS_CONTEXT", "16384"), "OLLAMA_FLASH_ATTENTION": "1",
            "OLLAMA_KV_CACHE_TYPE": "q8_0", "OLLAMA_KEEP_ALIVE": "-1", "OLLAMA_MAX_LOADED_MODELS": "1",
            "OLLAMA_NUM_PARALLEL": "1"}


def context_length(model: str) -> int:
    """How much this model can hold as it's loaded now. 8192 if that isn't known."""
    try:
        with urllib.request.urlopen((_ollama_host() or models.OLLAMA_URL) + "/api/ps", timeout=1) as r:
            return next((int(m.get("context_length") or 8192) for m in json.load(r).get("models") or []
                         if model in (m.get("model"), m.get("name"))), 8192)
    except Exception:
        return 8192


def start(cancel=None, wait: float = 25.0) -> bool:
    """Start Ollama hidden and wait until it answers. It keeps running after Iris quits, like the normal app."""
    if reachable():
        return True
    exe = shutil.which("ollama") or os.path.expandvars(r"%LOCALAPPDATA%\Programs\Ollama\ollama.exe")
    try:
        subprocess.Popen([exe, "serve"], stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, env={**os.environ, **SETTINGS}, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    except OSError as e:
        config.log(f"[ollama] couldn't start: {e}")
        return False
    config.log("[ollama] wasn't running; started it")
    end = time.time() + wait
    while time.time() < end and not (cancel is not None and cancel.is_set()):
        if reachable():
            return True
        time.sleep(0.3)
    return False


def unload(model: str):
    """Take one model out of GPU memory. Never raises."""
    try:
        req = urllib.request.Request((_ollama_host() or models.OLLAMA_URL) + "/api/generate",
                                     data=json.dumps({"model": model, "keep_alive": 0}).encode(),
                                     headers={"Content-Type": "application/json"})
        urllib.request.urlopen(req, timeout=5).read()
    except Exception as e:
        config.log(f"[ollama] couldn't unload {model}: {e}")


def unload_models(timeout: float = 3.0) -> list[str]:
    """Unload Iris's models from VRAM. Never raises, never blocks quitting for long.
    Returns the models it unloaded (for the log)."""
    host = _ollama_host()
    if not host:
        return []
    done = []
    for model in _local_models():
        try:
            req = urllib.request.Request(
                f"{host}/api/generate",
                data=json.dumps({"model": model, "keep_alive": 0}).encode(),
                headers={"Content-Type": "application/json"})
            urllib.request.urlopen(req, timeout=timeout).read()
            done.append(model)
        except Exception:
            # HTTP failed (Ollama busy/odd host) - fall back to the CLI if it's on PATH
            exe = shutil.which("ollama")
            if exe:
                try:
                    r = subprocess.run([exe, "stop", model], timeout=timeout, capture_output=True,
                                       creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
                    if r.returncode == 0:
                        done.append(model)
                except Exception:
                    pass
    config.log(f"[quit] freed GPU: {', '.join(done) or 'nothing to unload'}")
    return done
