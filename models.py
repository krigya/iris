"""The model switchboard: which AI answers what, and where it runs.

Four slots, set in .env:
  IRIS_FAST_MODEL     everyday replies, tools, the diary
  IRIS_SMART_MODEL    harder requests (explain, derive, compare, code...)
  IRIS_CODE_MODEL     writing code (default: the fast model). A local one is loaded for the job, then unloaded.
  IRIS_VISION_MODEL   anything about the screen. Screenshots only ever go to this slot.

Each value is a model name with an optional provider in front:
  ollama/qwen3-vl:8b-instruct     local, free, private
  openrouter/<maker>/<model>      needs OPENROUTER_API_KEY
  claude/claude-sonnet-5-6        needs CLAUDE_API_KEY
No provider = wherever ANTHROPIC_BASE_URL points (how it worked before the switchboard).

All three speak the Anthropic Messages API, so the rest of Iris doesn't care which one it's talking to.
"""
import os
from dataclasses import dataclass
from urllib.parse import urlparse

import anthropic

import config

OLLAMA_URL = "http://127.0.0.1:11434"                # never localhost (2 s IPv6 delay)
OPENROUTER_URL = "https://openrouter.ai/api"         # the SDK adds /v1/messages
CLAUDE_URL = "https://api.anthropic.com"
THINKING_MAX_TOKENS = 8000                           # hidden thinking counts towards max_tokens

_clients: dict[tuple, anthropic.Anthropic] = {}
_warned: set[str] = set()


def is_ollama(url: str | None) -> bool:
    if not url:
        return False
    u = urlparse(url)
    return u.port == 11434 or u.hostname in ("127.0.0.1", "localhost")


@dataclass(frozen=True)
class Slot:
    name: str                # fast / smart / vision
    provider: str            # ollama / openrouter / claude / custom
    model: str
    base_url: str
    api_key: str | None

    @property
    def local(self) -> bool:
        return self.provider == "ollama"

    def same_model(self, other: "Slot") -> bool:
        return (self.provider, self.model, self.base_url) == (other.provider, other.model, other.base_url)

    @property
    def client(self) -> anthropic.Anthropic:
        key = (self.provider, self.base_url, self.api_key)
        if key not in _clients:
            # base_url is always explicit: the SDK would otherwise pick up ANTHROPIC_BASE_URL (Ollama) from .env.
            kw = {"base_url": self.base_url}
            if self.provider == "openrouter":        # Bearer only; don't let the SDK add ANTHROPIC_API_KEY
                kw.update(auth_token=self.api_key, default_headers={"X-Api-Key": anthropic.Omit()})
            else:
                kw["api_key"] = self.api_key
            if not self.local:                       # give up quickly so the fast model can take over
                kw.update(timeout=30.0, max_retries=1)
            _clients[key] = anthropic.Anthropic(**kw)
        return _clients[key]

    @property
    def thinking_off(self) -> bool:
        """Hidden reasoning adds seconds, so it's off wherever that's allowed, except in a hosted smart slot."""
        if self.provider in ("ollama", "custom"):
            return True
        if self.name in ("smart", "code"):
            return False
        return "claude" not in self.model or "haiku" in self.model     # other current Claude models refuse "disabled"

    def params(self) -> dict:
        """model, max_tokens and provider-specific settings for messages.create / messages.stream."""
        p = {"model": self.model, "max_tokens": config.MAX_TOKENS}
        if self.thinking_off:
            p["thinking"] = {"type": "disabled"}
        else:
            p["max_tokens"] = THINKING_MAX_TOKENS
        if self.provider == "openrouter" and os.getenv("IRIS_OPENROUTER_DATA", "deny") != "allow":
            # her prompt contains his profile, notes and diary: skip hosts that keep or train on prompts
            p["extra_body"] = {"provider": {"data_collection": "deny"}}
        return p


def _resolve(name: str, value: str) -> Slot:
    prefix, _, rest = value.partition("/")
    if prefix in ("ollama", "openrouter", "claude") and rest:
        provider, model = prefix, rest
    elif value.startswith("claude-") and (not config.BASE_URL or is_ollama(config.BASE_URL)):
        provider, model = "claude", value
    elif is_ollama(config.BASE_URL):
        provider, model = "ollama", value
    elif config.BASE_URL:
        provider, model = "custom", value
    else:
        provider, model = "claude", value

    if provider == "ollama":
        url = config.BASE_URL if is_ollama(config.BASE_URL) else OLLAMA_URL
        return Slot(name, provider, model, url, "ollama")
    if provider == "openrouter":
        return Slot(name, provider, model, OPENROUTER_URL, os.getenv("OPENROUTER_API_KEY") or None)
    if provider == "custom":
        return Slot(name, provider, model, config.BASE_URL, config.API_KEY)
    # ANTHROPIC_API_KEY is just "ollama" when the brain is local, so only use it if it's meant for Claude
    key = os.getenv("CLAUDE_API_KEY") or (None if config.BASE_URL else config.API_KEY)
    return Slot(name, provider, model, CLAUDE_URL, key)


def slot(name: str) -> Slot:
    """The fast, smart or vision slot. One with no API key falls back to the fast slot."""
    value = {"fast": config.FAST_MODEL, "smart": config.SMART_MODEL, "vision": config.VISION_MODEL, "code": config.CODE_MODEL}[name]
    s = _resolve(name, value)
    if s.api_key or name == "fast":
        return s
    if name not in _warned:
        _warned.add(name)
        config.log(f"[models] no API key for the {name} model ({value}); using the fast model instead")
    return slot("fast")


def sees_images(s: Slot) -> bool:
    """Only the vision slot's model is ever sent screenshots."""
    return s.same_model(slot("vision"))


def summary() -> str:
    return " | ".join(f"{n}: {s.provider}/{s.model}" for n in ("fast", "smart", "code", "vision") for s in [slot(n)])
