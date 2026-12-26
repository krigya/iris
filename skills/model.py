"""'Which model / AI are you using?' answered from config, so it's always true."""
from urllib.parse import urlparse

import models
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


def _where(s) -> str:
    return {"claude": "through the Claude API", "ollama": "locally on your GPU through Ollama",
            "openrouter": "through OpenRouter"}.get(s.provider) or f"through {urlparse(s.base_url).hostname}"


@skill(r"(?:which|what) (?:ai|model|models|brain|llm|language model|a i)(?: (?:are|is) (?:you|this|that))?(?: (?:are you )?"
       r"(?:using|running|running on|on|use|powered by|based on))?|"
       r"what(?:'s| is) your (?:model|brain|llm)|what are you (?:running on|powered by|based on)|"
       r"what model (?:do you|are you) (?:use|using|run|running)")
def which_model(m, remote):
    fast, smart = models.slot("fast"), models.slot("smart")
    if fast.same_model(smart):
        return f"I'm running {_pretty(fast.model)}, {_where(fast)}."
    where = "" if _where(fast) == _where(smart) else f", {_where(fast)},"
    return (f"Everyday replies use {_pretty(fast.model)}{where} and harder ones use {_pretty(smart.model)}, "
            f"{_where(smart)}.")
