"""The core of Iris. Every interface (terminal, voice, phone) talks to this."""
import re
import threading
import time

import anthropic

import config
import models
import skills
from tools import get_schemas, run_tool, screen
from memory import activity, daily, learn, store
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
                "open_file", "game_action", "remember", "quick_command"}
CLAIMS_ACTION = re.compile(
    r"\b(i'?ve|i have|i)\s+(just\s+|now\s+|already\s+)?(typed|inserted|written|wrote|pasted|opened|pressed|"
    r"saved|put|entered|added|navigated|sent|muted|paused|skipped|turned|"
    r"dimmed|lowered|raised|closed|changed|adjusted|set|locked|started|cancelled|switched|moved|deleted)\b|\b(typed|inserted|pasted|saved) (it|that|this)\b|"
    r"\b(it'?s|is) (now )?(typed|inserted|open|opened|saved)\b|"
    r"(?:^|[.!?]\s*|\bi'?m (?:now )?|\bi am )(turning|setting|muting|pausing|pasting|typing|inserting|opening|locking) "
    r"(it|that|this|the|your|volume|down|up)\b|"
    r"\b(volume|timer|alarm|reminder|sound)('s| is| has been)? (now )?(set|muted|turned|cancelled)\b|"
    r"\b(enter|keys?|shortcut) (is |was |has been )?(now )?pressed\b|"
    r"(?:^|[.!?*]\s*)(typed|pasted|inserted|pressed|sent|done)\b", re.IGNORECASE)
ASKED_TO_OPEN = re.compile(r"\b(open|launch|start|load)\b", re.IGNORECASE)


def claims_action(reply: str, request: str) -> bool:
    """Does the reply say something was done? "Chrome's open" only counts if he asked for it to be opened."""
    reply = reply.replace("’", "'")                 # Qwen writes curly apostrophes
    return bool(CLAIMS_ACTION.search(reply) or
                (ASKED_TO_OPEN.search(request) and re.search(r"\w's (now )?(open|up and running)\b", reply)))


# Hands: never from the phone, he can't see where the keys would land.
HANDS = {"type_text", "insert_latex", "press_keys", "game_action", "open_chat"}

# "type / write / put / paste ... into ..." -> Iris's code writes and pastes it (the 8B model can't reliably
# pass long text to a tool, so this doesn't depend on it choosing to).
TYPE_INTENT = re.compile(
    r"\b(type|write|paste|put|jot|insert)\b[^.?!]{0,80}?\b(in|into|out|down|there|here|onto)\b|"
    r"\b(type|write|paste|insert) (it|that|this|them|those)\b|^insert\b", re.IGNORECASE)
# ...but not questions ("how do I write a loop in Python?") or things that aren't his document
NOT_TYPING = re.compile(
    r"^(what|how|why|when|where|who|which|should|do|does|did|is|are|am|was|were|have|has|if|i|remind|remember)\b|"
    r"\b(calendar|reminders?|your memory)\b", re.IGNORECASE)
WRITE_INSTRUCTIONS = (
    "You are now writing text that Iris's code will PASTE straight into the document Agastya is working in "
    "({where}). Output ONLY the exact text to insert - no preamble, no 'here is', no quotes around it, no "
    "sign-off. If he asked for something you said earlier, write that. If it's maths and he's in a LaTeX editor "
    "(Overleaf, a .tex file) write LaTeX; in Notepad or Word write plain text with simple maths like x^2 and "
    "sqrt(); in a code editor write code. His request: {request}")

# Requests worth the smarter (slower) model. Whole words only: "postcode" isn't "code".
DEEP = re.compile(
    r"\b(explain|analy[sz]e|derive|derivation|compare|debug|summari[sz]e|prove|proof|strategy|code|essay|"
    r"step by step|plan (a|an|my|the|out|for|me)|write (me |us )?(a|an|the|some|my)|"
    r"think (hard|harder|carefully)|(smart|smarter|big|bigger|better) (model|brain))\b", re.IGNORECASE)


# Greetings and small talk. She isn't told his window for these: a small model can't resist commenting on it.
SMALL_TALK = re.compile(
    r"(?:(?:hi|hey|hello|yo|hiya|sup|good (?:morning|afternoon|evening|night)|morning|evening|thanks|thank you|cheers|"
    r"(?:so )?how(?:'s| is| are)? (?:you|it going|things|life|your day)(?: doing| going)?(?: today| tonight)?|how you doing(?: today)?|"
    r"what's up|whats up|are you there|you there|can you hear me|talk to me|iris|mate|there|nice|cool|great|good|bye|"
    r"goodbye|see you(?: later)?|sorry|lol|haha)[\s,.!?]*)+", re.IGNORECASE)


# A question about his own life or past. She must look, not guess.
ABOUT_HIM = re.compile(
    r"^(?:(?:hey|hi|ok|okay|so|and|iris|wait|well|btw)[\s,]+)*(?:(?:what|when|where|who|which|how)\b.*\b(?:my|i|me)\b|"
    r"(?:do|did|have|can) (?:you|u|i)\b.*\b(?:remember|say|said|tell|told|mention(?:ed)?|know (?:my|about my|who my))\b|"
    r"do i have (?:a|any)\b)", re.IGNORECASE)
HOW_TO = re.compile(r"\b(?:how (?:do|can|should|would|to) (?:i|you)|should i|can i|if i|what if|on my screen|"
                    r"(?:what|which) (?:app|window)|leave off)\b", re.IGNORECASE)


_DAY = re.compile(r"\b(today|tomorrow|monday|tuesday|wednesday|thursday|friday|saturday|sunday)\b", re.IGNORECASE)


def look_up(text: str) -> tuple[str, dict] | None:
    """The tool a question about his day clearly needs. Code runs it first, because a small model often guesses instead."""
    t = skills.normalise(text)
    if not re.match(r"(?:what|when|where|which|how|am i|do i|have i|is there|are there|any|show|check|list)\b", t):
        return None
    if re.search(r"\b(?:le(?:ave|ft) off|(?:was|were) i (?:doing|working)|did i (?:do|work on))\b", t):
        if "last night" in t:
            return "what_was_i_doing", {"day": "yesterday", "from_hour": 18}
        return "what_was_i_doing", {"day": "yesterday" if "yesterday" in t else "today"} if "yesterday" in t or "today" in t else {"last_hours": 24}
    if re.search(r"\b(?:due|deadlines?|hand(?:ed)? in)\b", t):
        return "upcoming_deadlines", {}
    if re.search(r"\b(?:timetable|schedule|lectures?|seminars?|labs?|class(?:es)?|am i free|(?:do i have|have i got|is|'s) (?:on|planned)\b)", t):
        day = _DAY.search(t)
        return "get_schedule", {"day": day[1].lower()} if day else {"day": "today", "days": 14 if "next" in t else 1}
    return None


# Asking for code to be written or changed (not explained)
CODING = re.compile(
    r"^(?:.{0,40}\b)?(?:write|make|create|build|code|implement|give me|need|want|generate)\b.{0,80}\b(?:code|function|script|program|"
    r"class|algorithm|python|numpy|simulation of|solver)\b|\b(?:in|using|with) python\b|\bcode (?:up|me)\b|"
    r"\b(?:fix|debug|optimi[sz]e|refactor) (?:this|my|the) (?:code|function|script|program)\b", re.IGNORECASE)
CODE_CHANGE = re.compile(r"\b(?:make it|change|add|fix|rename|optimi[sz]e|remove|instead|now|faster|shorter|simpler|it (?:doesn't|does not|didn't) work|"
                         r"error|bug)\b", re.IGNORECASE)
NOT_CODING = re.compile(r"\b(?:essay|paragraph|email|letter|report|story|poem|summary)\b|\b(?:dress|post|zip|door) ?code\b|^(?:what|how does|why|explain|when|who|is|are|does)\b|\bexplain\b|\b(?:open|remind|remember)\b", re.IGNORECASE)


def wants_typing(text: str) -> bool:
    t = skills.normalise(text)                      # without "Hey, can you please ..."
    return bool(TYPE_INTENT.search(t)) and not NOT_TYPING.search(t)


def _plain(blocks: list) -> list[dict]:
    """A finished assistant turn as plain text and tool calls. Drops thinking (it's tied to the model and exact
    prompt that produced it) and empty text (Ollama sends it, Claude rejects it)."""
    out = []
    for b in blocks:
        b = b if isinstance(b, dict) else b.model_dump()
        if b["type"] == "text" and b["text"].strip():
            out.append({"type": "text", "text": b["text"]})
        elif b["type"] == "tool_use":
            out.append({k: b[k] for k in ("type", "id", "name", "input")})
    return out or [{"type": "text", "text": "[no reply]"}]


class Cancelled(Exception):
    """He pressed Stop."""


TYPED_NOTE = ("\n(He typed this in the chat window, so your reply is READ, not heard: ignore the voice mode rules. "
              "Normal numbers, markdown, code blocks and LaTeX maths are fine.)")


class Brain:
    def __init__(self):
        fast = models.slot("fast")
        if not fast.api_key:
            raise RuntimeError(f"No API key for the fast model ({fast.provider}) - see .env.example.")
        config.log(f"[models] {models.summary()}")
        self.history: list[dict] = []
        self._warned = False
        self._stream = None
        self._code: tuple | None = None             # (what he asked, the code, when), so "make it faster" works
        self._borrowed: str | None = None           # the coding model, while it's in the fast model's place
        self._swap_lock, self._swap_timer = threading.Lock(), None
        self.show_code = None                       # set by the session: puts code on screen when he asked by voice
        self.room = config.HISTORY_CHARS            # characters of chat she keeps; more if the model has space
        self.last_said: list[str] = []
        start_background_indexer()
        activity.start_tracker()
        daily.start_diary_writer(fast)
        learn.start()

    # ---------- routing ----------
    def pick_slot(self, text: str, force_deep: bool = False) -> models.Slot:
        if screen.SCREEN_INTENT.search(text):               # screenshots only go to the vision model
            return models.slot("vision")
        if force_deep or len(text) > 300 or DEEP.search(text):
            return models.slot("smart")
        return models.slot("fast")

    @staticmethod
    def _backup(slot: models.Slot, error: Exception) -> models.Slot | None:
        """The fast model, if a different one just failed (offline, bad key, out of credit...)."""
        fast = models.slot("fast")
        if slot.same_model(fast) or (slot.name == "vision" and not models.sees_images(fast)):
            return None
        config.log(f"[models] {slot.provider}/{slot.model} failed ({type(error).__name__}: {str(error)[:200]}); "
                   f"using {fast.model}")
        return fast

    # ---------- memory ----------
    def _trim_history(self):
        """Keep the last N messages, never starting mid tool-exchange."""
        size = sum(self._size(m) for m in self.history)
        if len(self.history) <= config.MAX_HISTORY and size <= self.room:
            return
        h = self.history[-config.MAX_HISTORY:]
        # Over budget: cut well below it, so this happens now and then rather than on every message (each cut makes
        # the model re-read). What mattered in the old part has been saved by memory/learn.py.
        while len(h) > 2 and sum(self._size(m) for m in h) > self.room * .6:
            h.pop(0)
        # must start with a plain user text message (not a tool_result)
        while h and not (h[0]["role"] == "user" and isinstance(h[0]["content"], str)):
            h.pop(0)
        self.history = h

    @staticmethod
    def _size(msg: dict) -> int:
        c = msg["content"]
        if isinstance(c, str):
            return len(c)
        return sum(8000 if (b.get("type") if isinstance(b, dict) else b.type) == "image" else len(str(b)) for b in c)

    @staticmethod
    def _personal(text: str) -> bool:
        return bool(ABOUT_HIM.search(text)) and not HOW_TO.search(text)

    def _facts(self, text: str) -> str:
        """Real information for this message, fetched by code before she answers."""
        if need := look_up(text):
            return f"\n(Looked up just now, so answer from this: {run_tool(*need)[:1800]})"
        return self._reminders(text)

    @staticmethod
    def _reminders(text: str) -> str:
        """Older memories that this message is about. Looked up by code, so she needn't think of searching."""
        shown = store.picture()
        personal = Brain._personal(text)
        found = [r for r in store.recall(text, limit=4, chats=personal)
                 if r.split("] ", 1)[1] not in shown and store._stripped(text) not in store._stripped(r)]
        if found:
            return "\n(From your memory: " + "; ".join(found) + ")"
        if personal:
            return ("\n(Your saved memories have nothing extra on this. Answer from this conversation or from what you know about "
                    "him above if it's there. Otherwise say you don't know. NEVER make up something about him.)")
        return ""

    def _drop_old_screenshots(self):
        """Keep only the newest screenshot in memory - each one is thousands of tokens."""
        for msg in self.history:
            if msg["role"] == "user" and isinstance(msg["content"], list):
                msg["content"] = [b if b.get("type") != "image" else {"type": "text", "text": "[older screenshot removed]"}
                                  for b in msg["content"]]

    def _messages(self, slot: models.Slot) -> list[dict]:
        """The history as this model may see it: no screenshots unless it's the vision model."""
        if models.sees_images(slot):
            return self.history
        return [{**m, "content": [b if b.get("type") != "image" else {"type": "text", "text": "[screenshot not shown]"}
                                  for b in m["content"]]}
                if m["role"] == "user" and isinstance(m["content"], list) else m for m in self.history]

    def _tidy_last_turn(self):
        for m in self.history:
            if m["role"] == "assistant" and isinstance(m["content"], list):
                m["content"] = _plain(m["content"])

    def _index(self, msg: dict) -> int:
        return next(i for i, m in enumerate(self.history) if m is msg)

    # ---------- code ----------
    # The coding model takes the fast model's place on the GPU, never sits next to it: both would need 12 GB.
    HOLD = 45                                       # seconds she keeps it, in case he wants a change

    def _borrow(self, slot: models.Slot, fast: models.Slot):
        from . import ollama
        with self._swap_lock:
            if self._swap_timer:
                self._swap_timer.cancel()
            if self._borrowed != slot.model:
                ollama.unload(fast.model)
                self._borrowed = slot.model

    def _give_back(self, reload: bool):
        """Unload the coding model. reload: also bring the fast one back now, so his next message is quick."""
        from . import ollama
        with self._swap_lock:
            if self._swap_timer:
                self._swap_timer.cancel()
                self._swap_timer = None
            if not self._borrowed:
                return
            ollama.unload(self._borrowed)
            self._borrowed = None
            if reload:
                self.warm_up(voice=True)

    def _give_back_later(self):
        with self._swap_lock:
            self._swap_timer = threading.Timer(self.HOLD, self._give_back, kwargs={"reload": True})
            self._swap_timer.daemon = True
            self._swap_timer.start()

    def _wants_code(self, text: str) -> bool:
        t = skills.normalise(text)
        if self._code and time.time() - self._code[2] < 900 and len(t) < 200 and CODE_CHANGE.search(t):
            return not re.match(r"(?:what|who|when|open|set|remind)\b", t)
        return bool(CODING.search(t)) and not NOT_CODING.search(t)

    def _write_code(self, user_text: str, voice: bool, check):
        """Write it, run it, fix it. Yields what to say; the code itself is shown, never read aloud."""
        from tools import window
        from . import coder, gpu
        fast, slot = models.slot("fast"), models.slot("code")
        if slot.local and (gpu.released or window.full_screen()):
            slot = fast                             # he's in a game: don't load a bigger model over it
        yield "Give me a moment.\n"
        if slot.local and fast.local and not slot.same_model(fast):
            self._borrow(slot, fast)

        def ask_with(s):
            def ask(messages):
                p = s.params()
                p["max_tokens"] = max(p["max_tokens"], 2500)
                with s.client.messages.stream(**p, system="You are a careful expert programmer.", messages=messages) as stream:
                    self._stream = stream
                    check()
                    return "".join(stream.text_stream)
            return ask
        past = []
        if self._code and time.time() - self._code[2] < 900 and not CODING.search(skills.normalise(user_text)):
            past = [{"role": "user", "content": self._code[0]}, {"role": "assistant", "content": f"```python\n{self._code[1]}\n```"}]
        try:
            try:
                code, status, detail = coder.write(user_text, ask_with(slot), past, check)
            except Exception as e:
                check()
                if not isinstance(e, anthropic.APIError) or slot.same_model(fast):
                    raise
                config.log(f"[models] {slot.model} failed for code ({type(e).__name__}); using {fast.model}")
                code, status, detail = coder.write(user_text, ask_with(fast), past, check)
        finally:
            if self._borrowed:
                self._give_back_later()
        check()
        clean = coder.without_checks(code)
        tested = len(re.findall(r"(?m)^\s*assert\b", code)) - len(re.findall(r"(?m)^\s*assert\b", clean))
        # say exactly what was and wasn't checked: passing her own checks doesn't prove it's right
        said = {"ok": "It runs" + (f" and passes the {tested} small check{'s' if tested != 1 else ''} I wrote for it. Try it on your own case too."
                                   if tested > 0 else ", but I haven't checked its answers."),
                "not run": f"I haven't run this, because {detail}.",
                "error": ("Careful with this one: it runs, but one of my own checks failed, so either the code or my check is wrong. "
                          if "AssertionError" in detail else "This still has a problem I couldn't fix. ")
                         + (detail.splitlines()[-1].replace("AssertionError: ", "") if detail else "")}[status]
        config.log(f"[code] {slot.model}: {status} {detail[:120]!r}")
        self._code = (user_text, clean, time.time())
        self.history += [{"role": "user", "content": stamp(user_text, show_window=False)},
                         {"role": "assistant", "content": f"```python\n{clean}\n```\n{said}"}]
        self._trim_history()
        block = f"```python\n{clean}\n```\n"
        if voice and self.show_code:
            self.show_code(block)
            yield f"It's in the chat window. {said}"
        else:
            yield block + said
        daily.log_turn(user_text, f"[wrote code] {said}")

    def close_stream(self):
        """Unblock a request that's waiting on the model (called from another thread by Stop)."""
        stream = self._stream
        if stream is not None:
            try:
                stream.close()
            except Exception:
                pass

    def note(self, user_text: str, reply: str):
        """An exchange handled by code, kept so she knows it happened."""
        self.history.append({"role": "user", "content": stamp(user_text)})
        self.history.append({"role": "assistant", "content": reply})
        daily.log_turn(user_text, reply)
        self._trim_history()

    def forget_unanswered(self) -> bool:
        """Drop a request that never got a reply, so it can be asked again. False if tools already ran for it."""
        last = self.history[-1] if self.history else None
        if last and last["role"] == "user":
            if isinstance(last["content"], list) and any(b.get("type") == "tool_result" for b in last["content"]):
                return False
            self.history.pop()
        return True

    def reset(self):
        self.history.clear()

    # ---------- main entry ----------
    def _system(self, slot: models.Slot, voice: bool = False) -> str:
        prompt = build_system_prompt()
        if voice:
            prompt += VOICE_RULES
        if slot.local:                   # local Qwen: skip hidden reasoning, it adds seconds of delay
            prompt += "\n/no_think"
        return prompt

    def warm_up(self, voice: bool = False):
        """Load the model AND pre-read Iris's instructions now, so the first real reply is fast."""
        fast = models.slot("fast")
        if not fast.local:
            return
        try:
            fast.client.messages.create(**{**fast.params(), "max_tokens": 1},
                                        system=self._system(fast, voice), tools=get_schemas(),
                                        messages=[{"role": "user", "content": stamp("hi")}])
        except Exception as e:
            print(f"[brain] warm-up failed: {e}")
        from . import ollama
        if ollama.context_length(fast.model) >= 16000:
            self.room = config.HISTORY_CHARS * 3
        self._warm_up_eyes()

    def _warm_up_eyes(self):
        """The first picture after the model loads takes 10-15 s, so look at one now, in the background."""
        vision = models.slot("vision")
        if not vision.local:
            return

        def look():
            try:
                from PIL import Image
                t = time.time()
                vision.client.messages.create(**{**vision.params(), "max_tokens": 1}, messages=[
                    {"role": "user", "content": [
                        {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg",
                                                     "data": screen.encode(Image.new("RGB", (1920, 1080), "white"))}},
                        {"type": "text", "text": "ok"}]}])
                config.log(f"[brain] ready to look at the screen ({time.time() - t:.1f}s)")
            except Exception as e:
                config.log(f"[brain] couldn't warm up vision: {type(e).__name__}: {e}")
        threading.Thread(target=look, daemon=True, name="iris-warm-eyes").start()

    def _write_and_type(self, user_text: str, content, slot: models.Slot, cancel=None) -> str:
        """Generate the text to insert (no tools, no chat), paste it at his cursor, and say it's done."""
        from memory.activity import current
        from tools.hands import paste_text
        where = current() or "his current window"
        request = WRITE_INSTRUCTIONS.format(where=where, request=user_text)
        if isinstance(content, list):          # screenshot attached
            msg = content[:-1] + [{"type": "text", "text": content[-1]["text"] + "\n\n" + request}]
        else:
            msg = f"{content}\n\n{request}"

        def write(s):
            p = s.params()
            p["max_tokens"] = max(p["max_tokens"], 2000)
            return s.client.messages.create(**p, system=build_system_prompt(),
                                            messages=self._messages(s) + [{"role": "user", "content": msg}])
        try:
            resp = write(slot)
        except anthropic.APIError as e:
            if not (backup := self._backup(slot, e)):
                raise
            resp = write(backup)
        text = "".join(b.text for b in resp.content if b.type == "text")
        text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
        if not text or resp.stop_reason == "refusal":
            return "I couldn't work out what to write there. Could you say it differently?"
        if cancel is not None and cancel.is_set():
            raise Cancelled
        result = paste_text(text)
        config.log(f"[tool] write_and_type -> {result} | {text[:100]!r}")
        done = result.startswith("Typed")
        self.history.append({"role": "user", "content": content})
        self.history.append({"role": "assistant", "content":
                             f"[Typed this into {where}]\n{text}" if done else f"[{result}]\n{text}"})
        self._trim_history()
        return f"Done, it's in {where.split(':')[0]}." if done else result

    def _skill_reply(self, user_text: str, remote: bool) -> str | None:
        """Fast path: simple requests (time, timers, volume, media, which model) answered by code, no LLM.
        The exchange still goes into history so follow-ups work."""
        reply = skills.handle(user_text, remote=remote)
        if reply:
            self.note(user_text, reply)
        return reply

    def chat_stream(self, user_text: str, force_deep: bool = False, voice: bool = False, remote: bool = False,
                    typed: bool = False, cancel=None):
        """Yield the reply text piece by piece as it's generated (runs tools in between).
        remote=True for messages from the phone (Telegram): no volume/media keys, no typing.
        typed=True: from the chat window (same permissions as voice). cancel: an Event that stops the reply."""
        self.last_said = said = []

        def check():
            if cancel is not None and cancel.is_set():
                raise Cancelled

        if not force_deep and (reply := self._skill_reply(user_text, remote)):
            said.append(reply)
            yield reply
            return
        typing = wants_typing(user_text)
        if typing and remote:
            yield "I can't type on your PC from your phone."
            return
        self._tidy_last_turn()
        if not typing and not remote and not screen.SCREEN_INTENT.search(user_text) and self._wants_code(user_text):
            for piece in self._write_code(user_text, voice and not typed, check):
                said.append(piece)
                yield piece
            return
        if self._borrowed:                          # back to normal chat: swap now, not in 45 seconds
            self._give_back(reload=False)
        slot = self.pick_slot(user_text, force_deep)
        content = (stamp(user_text, show_window=False) if SMALL_TALK.fullmatch(user_text.strip().replace("’", "'"))
                   # (nor for questions about his life, where the open window only leads her astray)
                   else stamp(user_text, show_window=not self._personal(user_text)) + self._facts(user_text)) + (TYPED_NOTE if typed else "")
        if screen.SCREEN_INTENT.search(user_text):          # he's asking about his screen: look first
            yield "Let me take a look.\n"
            print("\n[tool] screenshot (automatic)")
            # the vision model answers directly from the screenshot, not from a description of it
            self._drop_old_screenshots()
            title, image = screen.capture()
            content = [
                {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image}},
                {"type": "text", "text": f"{content}\n\n(Attached: a screenshot of his screen right now. "
                                         f"Active window: '{title}'. Read it carefully, including tables, "
                                         f"numbers, exponents and equations, and answer straight from it. "
                                         f"Everything you need is in the picture, so don't open or search for files.)"},
            ]
        if typing:                                          # he wants text typed into his document
            if isinstance(content, str):
                yield "On it.\n"
                slot = models.slot("smart")
            reply = self._write_and_type(user_text, content, slot, cancel)
            daily.log_turn(user_text, reply)
            yield reply
            return

        if voice and slot.name == "smart" and not slot.same_model(models.slot("fast")):
            yield "Give me a moment.\n"                    # bigger, slower model: don't leave him in silence
        self.history.append({"role": "user", "content": content})
        asked = self.history[-1]
        system = self._system(slot, voice)                  # fixed for the whole turn, even if a tool edits the notes
        tools_used, checked, mark = set(), False, 0
        try:
            for _ in range(config.MAX_TOOL_ROUNDS):
                while True:
                    before = len(said)
                    try:
                        with slot.client.messages.stream(**slot.params(), system=system, tools=get_schemas(),
                                                         messages=self._messages(slot)) as stream:
                            self._stream = stream
                            check()
                            for text in stream.text_stream:
                                check()
                                said.append(text)
                                yield text
                            check()                      # a closed stream can also just end early
                            final = stream.get_final_message()
                        break
                    except Exception as e:
                        check()                          # closing the stream makes it fail; that's just Stop
                        if not isinstance(e, anthropic.APIError):
                            raise
                        # only if she hasn't started this sentence: he shouldn't hear the answer twice
                        if len(said) > before or not (backup := self._backup(slot, e)):
                            raise
                        self._stream = None
                        slot, system = backup, self._system(backup, voice)
                        self._tidy_last_turn()
                self.history.append({"role": "assistant", "content": final.content})
                if slot.thinking_off and any(b.type == "thinking" for b in final.content) and not self._warned:
                    print("\n[brain] warning: the model is still 'thinking' before answering - this is slow")
                    self._warned = True

                if final.stop_reason != "tool_use":
                    # lie detector: she claimed she did something, but no action tool ran this turn
                    lied = not (tools_used & ACTION_TOOLS) and claims_action("".join(said[mark:]), user_text)
                    if lied and checked:                # told to use a tool and still only claimed it: own up
                        config.log("[check] still claimed it after the retry; corrected out loud")
                        said.append(" Actually, no, I haven't done that. Nothing happened.")
                        yield said[-1]
                        # keep the false claims out of her memory: a small model copies them
                        del self.history[self._index(asked) + 1:]
                        self.history.append({"role": "assistant", "content": "I couldn't do that, and nothing happened."})
                        checked = False
                    elif lied:
                        checked, mark = True, len(said)
                        claim = self.history[-1]
                        config.log(f"[check] claimed an action without a tool: {''.join(said)[:120]!r}")
                        self.history.append({"role": "user", "content": (
                            "(Automatic check from Iris's code, not from Agastya: you said you did something, "
                            "but you did NOT call any tool, so NOTHING happened. Call the correct tool right now. "
                            "If no tool can do it, say in one sentence that you can't do that yet.)")})
                        yield "\n"
                        continue
                    if not "".join(said).strip():      # never go silent
                        yield "Sorry, I lost my train of thought there. Could you say that again?"
                    if checked:                         # the retry worked: forget the claim and the telling-off
                        i = self._index(claim)
                        del self.history[i:i + 2]
                    daily.log_turn(user_text, "".join(said).strip())
                    self._trim_history()
                    return

                if said:
                    yield "\n"                     # end of a pre-tool sentence ("Let me check.") - speak it now
                results = []
                for block in final.content:
                    if block.type == "tool_use":
                        check()                          # Stop also stops anything she hasn't done yet
                        args = {**block.input, "remote": remote} if block.name == "quick_command" else block.input
                        result = ("Refused: you can't use the keyboard on his PC when he's texting from his phone. "
                                  "Tell him so." if remote and block.name in HANDS else run_tool(block.name, args))
                        if not (block.name == "quick_command" and result.startswith("NOT")):
                            tools_used.add(block.name)       # one that did nothing can't back up an "I've done it"
                        results.append({
                            "type": "tool_result",
                            "tool_use_id": block.id,
                            "content": result,
                        })
                self.history.append({"role": "user", "content": results})

            yield "I got stuck in a tool loop there. Try rephrasing?"
        except (GeneratorExit, Cancelled):
            # Interrupted mid-reply: record what she managed to say so history stays valid.
            daily.log_turn(user_text, "".join(said).strip() + " [interrupted]")
            last = self.history[-1]
            if last["role"] == "assistant" and isinstance(last["content"], list) and any(
                    b["type"] == "tool_use" for b in _plain(last["content"])):
                self.history.pop()                 # a tool call that never ran: hosted APIs reject it unanswered
            if self.history[-1]["role"] == "user":
                partial = "".join(said).strip()
                self.history.append({"role": "assistant",
                                     "content": (partial + " [interrupted]") if partial else "[interrupted]"})
            raise

    def chat(self, user_text: str, force_deep: bool = False, remote: bool = False) -> str:
        text = "".join(self.chat_stream(user_text, force_deep, remote=remote))
        return re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL).strip()
