"""The core of Iris. Every interface (terminal, voice, phone) talks to this."""
import anthropic

import config
from tools import get_schemas, run_tool
from .prompts import build_system_prompt

# Words that suggest a request needs the smarter (slower) model.
_DEEP_HINTS = (
    "explain", "plan", "analyse", "analyze", "code", "write", "derive",
    "compare", "debug", "summarise", "summarize", "prove", "strategy",
)


class Brain:
    def __init__(self):
        if not config.API_KEY:
            raise RuntimeError("ANTHROPIC_API_KEY missing - copy .env.example to .env and add your key.")
        self.client = anthropic.Anthropic(api_key=config.API_KEY, base_url=config.BASE_URL)
        self.history: list[dict] = []

    # ---------- routing ----------
    def pick_model(self, text: str, force_deep: bool = False) -> str:
        t = text.lower()
        if force_deep or len(t) > 300 or any(w in t for w in _DEEP_HINTS):
            return config.SMART_MODEL
        return config.FAST_MODEL

    # ---------- memory ----------
    def _trim_history(self):
        """Keep the last N messages, never starting mid tool-exchange."""
        if len(self.history) <= config.MAX_HISTORY:
            return
        h = self.history[-config.MAX_HISTORY:]
        # must start with a plain user text message (not a tool_result)
        while h and not (h[0]["role"] == "user" and isinstance(h[0]["content"], str)):
            h.pop(0)
        self.history = h

    def reset(self):
        self.history.clear()

    # ---------- main entry ----------
    def chat(self, user_text: str, force_deep: bool = False) -> str:
        self.history.append({"role": "user", "content": user_text})
        model = self.pick_model(user_text, force_deep)

        for _ in range(config.MAX_TOOL_ROUNDS):
            resp = self.client.messages.create(
                model=model,
                max_tokens=config.MAX_TOKENS,
                system=build_system_prompt(),
                tools=get_schemas(),
                messages=self.history,
            )
            self.history.append({"role": "assistant", "content": resp.content})

            if resp.stop_reason != "tool_use":
                self._trim_history()
                return "".join(b.text for b in resp.content if b.type == "text").strip()

            # Run every tool Claude asked for, send results back.
            results = []
            for block in resp.content:
                if block.type == "tool_use":
                    output = run_tool(block.name, block.input)
                    results.append({
                        "type": "tool_result",
                        "tool_use_id": block.id,
                        "content": output,
                    })
            self.history.append({"role": "user", "content": results})

        return "I got stuck in a tool loop there. Try rephrasing?"
