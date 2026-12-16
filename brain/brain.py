"""The core of Iris. Every interface (terminal, voice, phone) talks to this."""
import re

import anthropic

import config
import skills
from tools import get_schemas, run_tool, screen
from memory import activity, daily
from memory.file_index import start_background_indexer
from .prompts import build_system_prompt, stamp

VOICE_RULES = """

VOICE MODE - everything you write is read aloud by text-to-speech, so write exactly how a person would SAY it:
- Times the way people say them: "one pm", "half two", "quarter past ten" - never "13:00" or "1.00".
- Numbers and maths in words: "about zero point five seven seven", "the limit as n goes to infinity of H n minus the natural log of n".
- No symbols, equations, Greek letters, subscripts, lists, headings or markdown.
- Talk like a person, not a textbook: contractions, natural rhythm, 2-4 sentences unless he asks for more.
- If something really needs to be written down (derivations, code, long lists), give the spoken gist and offer to put it on screen."""

# Tools that actually DO something, and words that claim something was done.
ACTION_TOOLS = {"type_text", "insert_latex", "press_keys", "open_chat", "open_app", "open_website",
                "open_file", "game_action", "remember"}
CLAIMS_ACTION = re.compile(
    r"\b(i'?ve|i have|i)\s+(just\s+|now\s+|already\s+)?(typed|inserted|written|wrote|pasted|opened|pressed|"
    r"saved|put|entered|added|navigated|sent|muted|paused|skipped|turned)\b|\b(typed|inserted|pasted|saved) (it|that|this)\b|"
    r"\b(it'?s|is) (now )?(typed|inserted|open|opened|saved)\b", re.IGNORECASE)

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
        self._warned = False
        start_background_indexer()
        activity.start_tracker()
        daily.start_diary_writer(self.client, config.FAST_MODEL, self._no_think())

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

    def _drop_old_screenshots(self):
        """Keep only the newest screenshot in memory - each one is thousands of tokens."""
        for msg in self.history:
            if msg["role"] == "user" and isinstance(msg["content"], list):
                msg["content"] = [b if b.get("type") != "image" else {"type": "text", "text": "[older screenshot removed]"}
                                  for b in msg["content"]]

    def reset(self):
        self.history.clear()

    # ---------- main entry ----------
    def _system(self, voice: bool = False) -> str:
        prompt = build_system_prompt()
        if voice:
            prompt += VOICE_RULES
        if config.BASE_URL:              # local Qwen: skip hidden reasoning, it adds seconds of delay
            prompt += "\n/no_think"
        return prompt

    def warm_up(self, voice: bool = False):
        """Load the model AND pre-read Iris's instructions now, so the first real reply is fast."""
        try:
            self.client.messages.create(model=config.FAST_MODEL, max_tokens=1, **self._no_think(),
                                        system=self._system(voice), tools=get_schemas(),
                                        messages=[{"role": "user", "content": stamp("hi")}])
        except Exception as e:
            print(f"[brain] warm-up failed: {e}")

    def _no_think(self) -> dict:
        # Ollama: turn Qwen's hidden reasoning off (it added 2-9 s per reply). Not sent to the real Claude API.
        return {"thinking": {"type": "disabled"}} if config.BASE_URL else {}

    def _skill_reply(self, user_text: str, remote: bool) -> str | None:
        """Fast path: simple requests (time, timers, volume, media, which model) answered by code, no LLM.
        The exchange still goes into history so follow-ups work."""
        reply = skills.handle(user_text, remote=remote)
        if reply:
            self.history.append({"role": "user", "content": stamp(user_text)})
            self.history.append({"role": "assistant", "content": reply})
            daily.log_turn(user_text, reply)
            self._trim_history()
        return reply

    def chat_stream(self, user_text: str, force_deep: bool = False, voice: bool = False, remote: bool = False):
        """Yield the reply text piece by piece as it's generated (runs tools in between).
        remote=True for messages from the phone (Telegram): no volume/media keys."""
        if not force_deep and (reply := self._skill_reply(user_text, remote)):
            yield reply
            return
        content = stamp(user_text)
        if screen.SCREEN_INTENT.search(user_text):          # he's asking about his screen: look first
            yield "Let me take a look.\n"
            print("\n[tool] screenshot (automatic)")
            if screen.brain_sees_images():
                # brain can see: give it the actual screenshot, not a description of it
                self._drop_old_screenshots()
                title, image = screen.capture()
                content = [
                    {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image}},
                    {"type": "text", "text": f"{content}\n\n(Attached: a screenshot of his screen right now. "
                                             f"Active window: '{title}'. Read it carefully, including tables, "
                                             f"numbers, exponents and equations, and answer from it.)"},
                ]
            else:
                seen = run_tool("look_at_screen", {"question": user_text})
                content += f"\n\n<screen>\n{seen}\n</screen>\n(You just looked at his screen; answer from this.)"
        self.history.append({"role": "user", "content": content})
        model = self.pick_model(user_text, force_deep)
        said, tools_used, checked = [], set(), False
        try:
            for _ in range(config.MAX_TOOL_ROUNDS):
                with self.client.messages.stream(
                    model=model,
                    max_tokens=config.MAX_TOKENS,
                    system=self._system(voice),
                    tools=get_schemas(),
                    messages=self.history,
                    **self._no_think(),
                ) as stream:
                    for text in stream.text_stream:
                        said.append(text)
                        yield text
                    final = stream.get_final_message()
                self.history.append({"role": "assistant", "content": final.content})
                if any(b.type == "thinking" for b in final.content) and not self._warned:
                    print("\n[brain] warning: the model is still 'thinking' before answering - this is slow")
                    self._warned = True

                if final.stop_reason != "tool_use":
                    # lie detector: she claimed she did something, but no action tool ran this turn
                    if not checked and not (tools_used & ACTION_TOOLS) and CLAIMS_ACTION.search("".join(said)):
                        checked = True
                        config.log(f"[check] claimed an action without a tool: {''.join(said)[:120]!r}")
                        self.history.append({"role": "user", "content": (
                            "(Automatic check from Iris's code, not from Agastya: you said you did something, "
                            "but you did NOT call any tool, so NOTHING happened. Call the correct tool right now. "
                            "If no tool can do it, say in one sentence that you can't do that yet.)")})
                        yield "\n"
                        continue
                    if not "".join(said).strip():      # never go silent
                        yield "Sorry, I lost my train of thought there. Could you say that again?"
                    daily.log_turn(user_text, "".join(said).strip())
                    self._trim_history()
                    return

                if said:
                    yield "\n"                     # end of a pre-tool sentence ("Let me check.") - speak it now
                results = []
                for block in final.content:
                    if block.type == "tool_use":
                        tools_used.add(block.name)
                        results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": run_tool(block.name, block.input),
                        })
                self.history.append({"role": "user", "content": results})

            yield "I got stuck in a tool loop there. Try rephrasing?"
        except GeneratorExit:
            # Interrupted mid-reply: record what she managed to say so history stays valid.
            daily.log_turn(user_text, "".join(said).strip() + " [interrupted]")
            if self.history[-1]["role"] == "user":
                partial = "".join(said).strip()
                self.history.append({"role": "assistant",
                                     "content": (partial + " [interrupted]") if partial else "[interrupted]"})
            raise

    def chat(self, user_text: str, force_deep: bool = False, remote: bool = False) -> str:
        text = "".join(self.chat_stream(user_text, force_deep, remote=remote))
        return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
