"""Free the GPU when Iris quits.

OLLAMA_KEEP_ALIVE=-1 keeps the model in VRAM forever (good for speed), so quitting Iris
would otherwise leave ~6-10 GB of the 5070 Ti in use until Ollama itself is closed.
Same effect as `ollama stop <model>`: a request with keep_alive=0 unloads it immediately."""
import json
import os
import shutil
import subprocess
import urllib.request
from urllib.parse import urlparse

import config


def _ollama_host() -> str | None:
    """The Ollama server, or None if Iris is talking to a hosted API instead."""
    if os.getenv("OLLAMA_HOST_URL"):
        return os.getenv("OLLAMA_HOST_URL").rstrip("/")
    if not config.BASE_URL:
        return None
    u = urlparse(config.BASE_URL)
    if u.port == 11434 or u.hostname in ("127.0.0.1", "localhost"):
        return f"{u.scheme}://{u.hostname}:{u.port or 11434}"
    return None


def _local_models() -> list[str]:
    vision = os.getenv("IRIS_VISION_MODEL") or "qwen3-vl:8b-instruct"   # same default as tools/screen.py
    return list(dict.fromkeys(m for m in (config.FAST_MODEL, config.SMART_MODEL, vision) if m))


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
