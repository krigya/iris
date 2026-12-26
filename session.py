"""One conversation, however he talks to her. Voice and the chat window both send requests through here,
one at a time: yes/no answers first, then quit/sleep, then skills and the brain (Brain.chat_stream)."""
import queue
import threading
import time

import anthropic

import config
import models
from brain.brain import Cancelled
from tools import confirm
from voice import intent


def plain_error(e: Exception) -> str:
    """What went wrong, in words he can act on. The details go to the log."""
    config.log(f"[error] {type(e).__name__}: {e}")
    if isinstance(e, anthropic.APITimeoutError):
        return "The model took too long to answer. Try again in a moment."
    if isinstance(e, anthropic.APIConnectionError):
        return "I can't reach the model. Check that Ollama is running."
    if isinstance(e, anthropic.AuthenticationError):
        return "The model's API key was refused. Check the key in your .env file."
    if isinstance(e, anthropic.NotFoundError):
        return "That model isn't installed. Check the model names in your .env file."
    if isinstance(e, anthropic.APIError):
        return "The model had a problem answering. Try again in a moment."
    return "Something went wrong there. The details are in the log."


WAITING_LINES = ("Let me take a look.", "Give me a moment.", "On it.", "")      # said before the answer
SLOW_AFTER = 6.0                   # seconds with no answer before she says why


class Request:
    def __init__(self):
        self.cancel = threading.Event()


class Session:
    def __init__(self, ui, on_quit=lambda: None, on_sleep=lambda asleep: None, rest=lambda: "idle"):
        self.failed = False
        self.ui, self.on_quit, self.on_sleep, self.rest = ui, on_quit, on_sleep, rest
        self.brain = self.speaker = None
        self.quitting = False
        self.ready = threading.Event()             # set once the brain is loaded
        self.current: Request | None = None
        self.last_reply, self.spoke_until, self.speaking = "", 0.0, False    # so the mic can ignore her own voice
        self._lock = threading.Lock()              # only one request at a time
        self._typed: queue.Queue = queue.Queue()
        threading.Thread(target=self._typed_worker, daemon=True, name="iris-typed").start()

    # ---------- the chat window's side (returns at once) ----------
    def submit(self, text: str, speak: bool = False):
        """A typed message. Whatever she's saying stops, then this runs."""
        self.stop()
        self._typed.put((text, speak))

    def stop(self):
        """Stop the current reply and any speech. Never blocks the caller."""
        req = self.current
        if req:
            req.cancel.set()
            threading.Thread(target=self._cut_off, daemon=True).start()

    def _cut_off(self):
        if self.brain:
            self.brain.close_stream()
        if self.speaker:
            self.speaker.stop()

    def _typed_worker(self):
        while True:
            text, speak = self._typed.get()
            self.ready.wait()
            try:
                self.run(text, typed=True, speak=speak)
            except Exception as e:
                self.ui.notice(plain_error(e))
                self.ui.state(self.rest())

    # ---------- the shared path ----------
    def run(self, text: str, typed: bool = False, speak: bool = True, on_first_audio=None, first_piece=None):
        """Answer one request. Returns the audio he interrupted her with, if any."""
        with self._lock:
            if self.brain:
                self.brain.show_code = self.ui.code
            req = self.current = Request()
            self.ui.busy(True)
            self.ui.heard(text, typed)
            self.ui.state("thinking")
            self.ui.reply_start(typed)
            said = []
            self.failed = False
            slow = threading.Timer(SLOW_AFTER, self._explain_wait, (req,))
            slow.daemon = True
            slow.start()

            def out():
                gen = self._pieces(text, typed, req)
                try:
                    for piece in gen:
                        if req.cancel.is_set():
                            break
                        if first_piece:
                            first_piece()
                        if piece.strip() not in WAITING_LINES:
                            slow.cancel()                # a real answer has started
                        said.append(piece)
                        self.ui.reply_piece(piece)
                        yield piece
                finally:
                    gen.close()

            def started():
                self.speaking = True
                self.ui.state("speaking")
                if on_first_audio:
                    on_first_audio()

            captured = None
            try:
                if speak:
                    # typed: the mic may hear her, but only voice requests can be interrupted by voice
                    captured = self.speaker.speak_stream(out(), interruptible=not typed, on_first_audio=started,
                                                         cancelled=req.cancel.is_set)
                else:
                    for _ in out():
                        pass
            finally:
                slow.cancel()
                self.speaking = False
                if speak:
                    self.last_reply, self.spoke_until = "".join(said), time.time()
                self.ui.confirm(confirm.pending())
                self.ui.busy(False)
                if not self.failed and not req.cancel.is_set():
                    self.ui.problem(None)          # an answer got through, so any earlier problem is over
                self.ui.state(self.rest())
                self.current = None
        if self.quitting:
            self.on_quit()
        return captured

    def _fail(self, why: str) -> str:
        """Show it on the orb too. It clears after the next answer that works."""
        self.failed = True
        self.ui.problem(why)
        return why

    def _explain_wait(self, req):
        """Nothing for a while: say why, so "thinking" never looks like she's frozen."""
        from brain import ollama
        fast = models.slot("fast")
        if req.cancel.is_set() or self.current is not req:
            return
        if fast.local and not ollama.loaded(fast.model):
            self.ui.hint("The model is still loading. After Ollama restarts or updates this can take a minute.")
        else:
            self.ui.hint("Still working on it. Press Stop if you don't want to wait.")

    def _pieces(self, text, typed, req):
        answer = confirm.answer(text)
        if answer:
            self.brain.note(text, answer)
            yield answer
            return
        if intent.wants_quit(text):
            self.quitting = True                   # once she's finished saying it
            yield "Powering down."
            return
        if typed and intent.wants_wake(text):
            self.on_sleep(False)
            yield "I'm back."
            return
        if intent.wants_sleep(text):
            self.on_sleep(True)
            yield "Going quiet. Wake me when you need me."
            return
        for attempt in (1, 2):
            try:
                for piece in self.brain.chat_stream(text, voice=True, typed=typed, cancel=req.cancel):
                    yield piece
                break
            except Cancelled:
                return
            except anthropic.APIConnectionError as e:
                from brain import ollama
                if attempt == 1 and not self.brain.last_said and not ollama.reachable():
                    yield "Ollama isn't running, starting it now.\n"
                    if ollama.start(req.cancel):
                        if self.brain.forget_unanswered():
                            continue
                        yield "It's running now. Ask me that again."
                        return
                    if req.cancel.is_set():
                        return
                    yield self._fail("I couldn't start Ollama. Try opening it from the Start menu.")
                    return
                yield self._fail(plain_error(e))
                return
            except Exception as e:
                yield self._fail(plain_error(e))
                return
        question = confirm.pending()               # she must actually have asked it
        if question and not req.cancel.is_set():
            if question.lower() not in "".join(self.brain.last_said).lower():
                yield f"\n{question}"
