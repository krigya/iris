"""'Which model / AI are you using?' answered from config, so it's always true."""
from urllib.parse import urlparse

import config
from . import skill


def _pretty(model: str) -> str:
    """'qwen3-vl:8b-instruct' -> 'Qwen3 VL 8B', 'claude-haiku-5-5' -> 'Claude Haiku 5.5'."""
    m = model.split("/")[-1].replace("-instruct", "").replace(":latest", "")
    parts = m.replace(":", " ").replace("-", " ").split()
    if parts and parts[0] == "claude":
        nums = [p for p in parts if p.isdigit()]
        words = [p.capitalize() for p in parts if not p.isdigit()]
        return " ".join(words) + (f" {'.'.join(nums)}" if nums else "")
    out = []
    for p in parts:
        out.append(p.upper() if len(p) <= 3 or p[:-1].isdigit() else p.capitalize())
    return " ".join(out).replace("QWEN", "Qwen")


def _where() -> str:
    if not config.BASE_URL:
        return "through the Claude API"
    u = urlparse(config.BASE_URL)
    if u.port == 11434 or u.hostname in ("127.0.0.1", "localhost"):
        return "locally on your GPU through Ollama"
    return f"through {u.hostname}"


@skill(r"(?:which|what) (?:ai|model|models|brain|llm|language model|a i)(?: (?:are|is) (?:you|this|that))?(?: (?:are you )?"
       r"(?:using|running|running on|on|use|powered by|based on))?|"
       r"what(?:'s| is) your (?:model|brain|llm)|what are you (?:running on|powered by|based on)|"
       r"what model (?:do you|are you) (?:use|using|run|running)")
def which_model(m, remote):
    fast, smart = _pretty(config.FAST_MODEL), _pretty(config.SMART_MODEL)
    if fast == smart:
        return f"I'm running {fast}, {_where()}."
    return f"Everyday replies use {fast} and harder ones use {smart}, {_where()}."
