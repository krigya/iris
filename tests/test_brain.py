"""Model switchboard, routing and trust tests. No GPU, Ollama, network or key presses needed:
    python -m unittest tests.test_brain -v"""
import json
import os
import threading
import unittest
from unittest import mock

import anthropic
import httpx2 as httpx          # what the anthropic SDK uses

import brain.brain as bb
import models
from brain import ollama

LOCAL = "http://127.0.0.1:11434"
QWEN = "qwen3-vl:8b-instruct"


def sse(blocks, stop="end_turn"):
    """An Anthropic-style event stream for the given content blocks."""
    ev = [("message_start", {"message": {"id": "m", "type": "message", "role": "assistant", "content": [],
                                         "model": "x", "stop_reason": None, "stop_sequence": None,
                                         "usage": {"input_tokens": 1, "output_tokens": 1}}})]
    for i, b in enumerate(blocks):
        if b["type"] == "text":
            start, delta = {"type": "text", "text": ""}, {"type": "text_delta", "text": b["text"]}
        elif b["type"] == "thinking":
            start, delta = {"type": "thinking", "thinking": "", "signature": ""}, \
                           {"type": "signature_delta", "signature": "sig"}
        else:
            start, delta = {**b, "input": {}}, {"type": "input_json_delta", "partial_json": json.dumps(b["input"])}
        ev += [("content_block_start", {"index": i, "content_block": start}),
               ("content_block_delta", {"index": i, "delta": delta}), ("content_block_stop", {"index": i})]
    ev += [("message_delta", {"delta": {"stop_reason": stop, "stop_sequence": None}, "usage": {"output_tokens": 1}}),
           ("message_stop", {})]
    return "".join(f"event: {t}\ndata: {json.dumps({'type': t, **d})}\n\n" for t, d in ev)


TEXT = lambda t: {"type": "text", "text": t}
TOOL = lambda name, **kw: {"type": "tool_use", "id": "call_1", "name": name, "input": kw}


class Base(unittest.TestCase):
    """The real Anthropic SDK talking to a fake server, so headers, URLs and bodies are the real ones."""
    fast, smart, vision, base_url = QWEN, QWEN, QWEN, LOCAL
    env, code = {}, None

    def setUp(self):
        self.requests, self.replies, self.pasted, self.ran = [], [], [], []
        real = httpx.Client.send

        def send(client, req, **kw):
            body = json.loads(req.content)
            self.requests.append((req, body))
            reply = self.replies.pop(0) if self.replies else sse([TEXT("Okay.")])
            if isinstance(reply, int):
                return httpx.Response(reply, json={"type": "error", "error": {"type": "e", "message": "no"}}, request=req)
            if body.get("stream"):
                return httpx.Response(200, text=reply, headers={"content-type": "text/event-stream"}, request=req)
            return httpx.Response(200, json=reply, request=req)

        env = {"CLAUDE_API_KEY": "", "OPENROUTER_API_KEY": "", "ANTHROPIC_API_KEY": "ollama",
               "ANTHROPIC_BASE_URL": LOCAL, "OLLAMA_HOST_URL": "", "IRIS_OPENROUTER_DATA": "deny", **self.env}

        def tool(name, args):
            self.ran.append(name)
            return "Saved."
        for p in [mock.patch.dict(os.environ, env), mock.patch.object(httpx.Client, "send", send),
                  mock.patch("config.BASE_URL", self.base_url), mock.patch("config.API_KEY", "ollama"),
                  mock.patch("config.FAST_MODEL", self.fast), mock.patch("config.SMART_MODEL", self.smart),
                  mock.patch("config.VISION_MODEL", self.vision), mock.patch("config.CODE_MODEL", self.code or self.fast),
                  mock.patch("config.log"),
                  mock.patch.object(bb, "start_background_indexer"), mock.patch.object(bb.activity, "start_tracker"),
                  mock.patch.object(bb.daily, "start_diary_writer"), mock.patch.object(bb.daily, "log_turn"),
                  mock.patch.object(bb.learn, "start"),
                  mock.patch.object(bb, "stamp", lambda t, show_window=True: t if show_window else f"[no window] {t}"), mock.patch.object(bb, "run_tool", tool),
                  mock.patch.object(bb.screen, "capture", lambda: ("Window", "aW1n")),
                  mock.patch("memory.activity.current", lambda: "Notepad: essay"),
                  mock.patch("tools.hands.paste_text", lambda t: self.pasted.append(t) or "Typed 5 characters into Notepad."),
                  mock.patch("time.sleep")]:
            p.start()
            self.addCleanup(p.stop)
        models._clients.clear()
        models._warned.clear()
        self.addCleanup(models._clients.clear)
        self.brain = bb.Brain()

    def sent(self, i=-1):
        return self.requests[i][1]


class AllLocal(Base):
    """The current .env: everything on Ollama, exactly as before the switchboard."""

    def test_unchanged(self):
        self.assertEqual(self.brain.chat("tell me a joke"), "Okay.")
        req, body = self.requests[0]
        self.assertEqual(str(req.url), LOCAL + "/v1/messages")
        self.assertEqual(body["model"], QWEN)
        self.assertEqual(body["thinking"], {"type": "disabled"})
        self.assertEqual(body["max_tokens"], 2048)
        self.assertTrue(body["system"].endswith("/no_think"))

    def test_no_filler_when_smart_is_the_same_model(self):
        self.assertEqual("".join(self.brain.chat_stream("explain entropy", voice=True)), "Okay.")

    def test_unloads_every_local_model_once(self):
        self.assertEqual(ollama._local_models(), [QWEN])
        self.assertEqual(ollama._ollama_host(), LOCAL)

    def test_interrupted_before_a_tool_ran(self):
        self.replies = [sse([TEXT("Let me check."), TOOL("find_files", query="x")], "tool_use")]
        gen = self.brain.chat_stream("find x")
        next(gen), next(gen)                       # the sentence, then the pause before the tool
        gen.close()
        self.assertEqual(self.brain.history[-1], {"role": "assistant", "content": "Let me check. [interrupted]"})
        self.assertEqual(self.ran, [])


class ClaudeSmart(Base):
    smart, env = "claude/claude-sonnet-5-6", {"CLAUDE_API_KEY": "sk-ant-test"}

    def test_routing(self):
        self.brain.chat("tell me a joke")
        self.assertEqual(self.requests[0][0].url.host, "127.0.0.1")
        out = "".join(self.brain.chat_stream("explain entropy", voice=True))
        self.assertTrue(out.startswith("Give me a moment.\n"))
        req, body = self.requests[1]
        self.assertEqual(str(req.url), "https://api.anthropic.com/v1/messages")
        self.assertIn("sk-ant-test", (req.headers.get("x-api-key") or "") + req.headers.get("authorization", ""))
        self.assertNotIn("thinking", body)          # Sonnet 5.6 rejects "disabled"
        self.assertGreater(body["max_tokens"], 4000)
        self.assertNotIn("/no_think", body["system"])

    def test_deep_words_are_whole_words(self):
        for t in ["what's the postcode for UCL", "which planet is closest", "is it approved"]:
            self.assertEqual(self.brain.pick_slot(t).name, "fast", t)
        for t in ["derive the Rydberg formula", "summarise my notes", "think hard about it", "use the smart model"]:
            self.assertEqual(self.brain.pick_slot(t).name, "smart", t)

    def test_falls_back_to_fast(self):
        self.replies = [401, sse([TEXT("Local answer.")])]
        self.assertEqual(self.brain.chat("explain entropy"), "Local answer.")
        self.assertEqual(self.requests[-1][0].url.host, "127.0.0.1")

    def test_screenshots_never_leave_the_vision_model(self):
        self.brain.chat("explain what's on my screen")
        self.assertEqual(self.requests[0][0].url.host, "127.0.0.1")
        self.assertIn("aW1n", json.dumps(self.sent()))
        self.brain.chat("explain that again in detail")
        self.assertEqual(self.requests[1][0].url.host, "api.anthropic.com")
        self.assertNotIn("aW1n", json.dumps(self.sent()))

    def test_thinking_kept_within_a_turn_and_dropped_after(self):
        self.replies = [sse([{"type": "thinking"}, TOOL("remember", note="x")], "tool_use"), sse([TEXT("Noted.")])]
        self.brain.chat("explain entropy")
        self.assertIn('"thinking"', json.dumps(self.sent()["messages"]))
        self.assertEqual(self.sent(0)["system"], self.sent(1)["system"])
        self.brain.chat("explain it again")
        self.assertNotIn('"thinking"', json.dumps(self.sent()["messages"]))

    def test_unloads_only_local(self):
        self.assertEqual(ollama._local_models(), [QWEN])


class OpenRouterSmart(Base):
    smart, env = "openrouter/nvidia/some-model", {"OPENROUTER_API_KEY": "or-test"}

    def test_request(self):
        self.brain.chat("explain entropy")
        req, body = self.requests[0]
        self.assertEqual(str(req.url), "https://openrouter.ai/api/v1/messages")
        self.assertEqual(req.headers["authorization"], "Bearer or-test")
        self.assertNotIn("x-api-key", req.headers)
        self.assertEqual(body["model"], "nvidia/some-model")
        self.assertEqual(body["provider"], {"data_collection": "deny"})


class MissingKey(Base):
    smart = "claude/claude-sonnet-5-6"

    def test_uses_fast(self):
        self.brain.chat("explain entropy")
        self.assertEqual(self.requests[0][0].url.host, "127.0.0.1")


class Typing(Base):
    REPLY = {"id": "m", "type": "message", "role": "assistant", "model": "x", "content": [TEXT("Hello")],
             "stop_reason": "end_turn", "stop_sequence": None, "usage": {"input_tokens": 1, "output_tokens": 1}}

    def test_intent(self):
        for t in ["write a paragraph about stars in my document", "type hello in here", "Iris, type that",
                  "can you insert the quadratic formula", "paste it into notepad"]:
            self.assertTrue(bb.wants_typing(t), t)
        for t in ["how do I write a loop in Python", "what should I put in my report", "tell me a joke",
                  "put it in my calendar", "I put it in the drawer"]:
            self.assertFalse(bb.wants_typing(t), t)

    def test_pastes(self):
        self.replies = [self.REPLY]
        self.assertIn("Done, it's in Notepad.", self.brain.chat("type hello in here"))
        self.assertEqual(self.pasted, ["Hello"])

    def test_failed_paste_is_not_done(self):
        self.replies = [self.REPLY]
        with mock.patch("tools.hands.paste_text", lambda t: "Didn't type: the active window is the terminal."):
            reply = self.brain.chat("type hello in here")
        self.assertNotIn("Done", reply)
        self.assertIn("Didn't type", self.brain.history[-1]["content"])

    def test_never_from_the_phone(self):
        self.assertIn("can't type", self.brain.chat("type hello in here", remote=True))
        self.replies = [sse([TOOL("press_keys", keys="ctrl+s")], "tool_use"), sse([TEXT("I can't from there.")])]
        self.brain.chat("save the document", remote=True)
        self.assertEqual((self.pasted, self.ran), ([], []))


class Honesty(Base):
    """Things she really said on 28 Nov and 16 Dec without doing anything."""

    def test_claims(self):
        for ask, reply in [("can we turn it down", "Turning the volume down to 50 percent."),
                           ("turn it down", "Volume set to 50%."), ("make things calmer", "I\u2019ve dimmed the screen brightness."),
                           ("press enter", "Enter pressed."), ("yes", "Done."),
                           ("type that", "I\u2019ve typed it in the chat."),
                           ("type that", "Got it.  \n*Lowkey.*  \nTyped. Let me know."),
                           ("open YouTube", "YouTube\u2019s open in Chrome, sir.")]:
            self.assertTrue(bb.claims_action(reply, ask), reply)
        for ask, reply in [("what's on Monday", "You have three lectures on Monday."),
                           ("what am I using", "Chrome\u2019s open, with Discord behind it."),
                           ("what's a comet", "A comet is a ball of ice and dust.")]:
            self.assertFalse(bb.claims_action(reply, ask), reply)

    def test_owns_up_if_the_retry_lies_too(self):
        self.replies = [sse([TEXT("Volume set to 50%.")]), sse([TEXT("I\u2019ve turned it down.")])]
        self.assertTrue(self.brain.chat("make things calmer").endswith("I haven't done that. Nothing happened."))
        self.assertEqual(len(self.requests), 2)
        self.assertNotIn("50%", json.dumps(self.brain.history))          # or a small model starts copying it
        self.assertEqual([m["role"] for m in self.brain.history], ["user", "assistant"])

    def test_retry_that_admits_it_is_left_alone(self):
        self.replies = [sse([TEXT("Volume set to 50%.")]), sse([TEXT("I can't do that yet.")])]
        self.assertTrue(self.brain.chat("make things calmer").endswith("I can't do that yet."))
        self.assertNotIn("50%", json.dumps([m["content"] for m in self.brain.history], default=str))
        self.assertEqual([m["role"] for m in self.brain.history], ["user", "assistant"])


class FreeGpuInGames(unittest.TestCase):
    def test_frees_and_comes_back(self):
        from brain import gpu
        clock, did = [1000.0], []
        k = gpu.Keeper(free=lambda: did.append("free"), load=lambda: did.append("load"), now=lambda: clock[0])
        self.addCleanup(setattr, gpu, "released", False)

        def go(seconds, full, busy=False):
            for _ in range(int(seconds)):
                clock[0] += 1
                k.tick(full, busy)
            for t in [t for t in threading.enumerate() if t.name == "iris-gpu"]:
                t.join(2)
            return list(did)
        with mock.patch("config.log"):
            self.assertEqual(go(100, False), [])
            self.assertEqual(go(10, True), [])                         # just a glance
            self.assertEqual(go(30, True), ["free"])
            self.assertEqual(go(300, True), ["free"])                  # once, not over and over
            self.assertEqual(go(3, True, busy=True), ["free"])         # he asks something mid-game
            self.assertEqual(go(30, True), ["free"])                   # she stays ready for a follow-up
            self.assertEqual(go(60, True), ["free", "free"])
            self.assertEqual(go(2, False), ["free", "free", "load"])


class NeverGuessAboutHim(Base):
    def last(self, text):
        self.brain.chat(text)
        return json.dumps(self.sent()["messages"][-1])

    def test_told_when_nothing_is_known(self):
        with mock.patch.object(bb.store, "recall", return_value=[]), mock.patch.object(bb.store, "picture", return_value=""):
            for t in ("what did I get on my chemistry exam", "what's my girlfriend's name", "do you remember my locker code",
                      "hey iris, when is my dentist appointment"):
                self.assertIn("nothing extra on this", self.last(t), t)
            for t in ("what's the capital of Peru", "how do I integrate x squared", "tell me a joke", "which app am I in"):
                self.assertNotIn("nothing extra on this", self.last(t), t)

    def test_given_what_is_known(self):
        with mock.patch.object(bb.store, "recall", return_value=["[2026-12-02] he said: \"tutoring is on Thursdays\""]), \
             mock.patch.object(bb.store, "picture", return_value=""):
            self.assertIn("Thursdays", self.last("what did I say about my tutoring"))


class LongChats(Base):
    def test_never_outgrows_the_model(self):
        self.replies = [sse([TEXT("word " * 300)]) for _ in range(40)]
        for i in range(40):
            self.brain.chat(f"tell me more about topic {i}")
            size = sum(self.brain._size(m) for m in self.brain.history)
            self.assertLessEqual(size, self.brain.room, i)
        self.assertEqual(self.brain.history[0]["role"], "user")
        self.assertIn("topic 39", json.dumps(self.brain.history, default=str))


class LooksUpFirst(unittest.TestCase):
    def test_right_tool(self):
        for t, want in {"when's my next problem sheet due": ("upcoming_deadlines", {}),
                        "what do I have on Monday": ("get_schedule", {"day": "monday"}),
                        "when is my next lecture": ("get_schedule", {"day": "today", "days": 14}),
                        "where did I leave off last night": ("what_was_i_doing", {"day": "yesterday", "from_hour": 18}),
                        "what was i working on": ("what_was_i_doing", {"last_hours": 24})}.items():
            self.assertEqual(bb.look_up(t), want, t)
        for t in ("explain the first law", "what's the capital of Peru", "open the lab report", "tell me a joke"):
            self.assertIsNone(bb.look_up(t), t)


def block(code):
    return sse([TEXT(f"```python\n{code}\n```")])


class Coding(Base):
    code = "ollama/big:8b"
    GOOD = "def double(x):\n    return 2 * x\n\n# checks\nassert double(2) == 4\nassert double(0) == 0"

    def setUp(self):
        super().setUp()
        self.unloaded = []
        for p in (mock.patch("brain.ollama.unload", self.unloaded.append), mock.patch.object(bb.Brain, "warm_up"),
                  mock.patch("tools.window.full_screen", lambda: self.game)):
            p.start()
            self.addCleanup(p.stop)
        self.game = False

    def ask(self, text, **k):
        return "".join(self.brain.chat_stream(text, **k))

    def test_fixes_its_own_mistake(self):
        self.replies = [block("def double(x)\n    return x"), block(self.GOOD)]
        out = self.ask("write a python function that doubles a number", typed=True)
        self.assertIn("return 2 * x", out)
        self.assertNotIn("assert", out)
        self.assertIn("passes the 2 small checks", out)
        self.assertIn("SyntaxError", json.dumps(self.sent()["messages"]))
        self.assertEqual({r[1]["model"] for r in self.requests}, {"big:8b"})
        self.assertEqual(self.unloaded, [QWEN])                        # never both at once
        self.brain._give_back(reload=True)                             # what the timer does
        self.assertEqual(self.unloaded, [QWEN, "big:8b"])
        self.brain.warm_up.assert_called_once()

    def test_honest_when_it_cannot_fix_it(self):
        self.replies = [block("assert 1 == 2")] * 3
        out = self.ask("write a python script", typed=True)
        self.assertIn("Careful with this one", out)
        self.assertIn("1 == 2 failed", out)
        self.assertEqual(len(self.requests), 3)

    def test_risky_code_is_shown_but_never_run(self):
        self.replies = [block("import os\nos.remove('x')")]
        out = self.ask("write a python script that deletes a file", typed=True)
        self.assertIn("haven't run this, because it uses os", out)

    def test_follow_up_changes_the_same_code(self):
        self.replies = [block(self.GOOD), block(self.GOOD)]
        self.ask("write a python function that doubles a number", typed=True)
        self.ask("make it faster", typed=True)
        self.assertIn("def double", json.dumps(self.sent()["messages"]))
        self.assertEqual(self.sent()["model"], "big:8b")
        self.assertEqual(self.unloaded, [QWEN])                        # kept for the change, not swapped twice
        self.ask("tell me a joke", typed=True)
        self.assertEqual((self.unloaded, self.sent()["model"]), ([QWEN, "big:8b"], QWEN))

    def test_by_voice_it_is_shown_not_read_out(self):
        self.replies, shown = [block(self.GOOD)], []
        self.brain.show_code = shown.append
        out = self.ask("write a python function that doubles a number", voice=True)
        self.assertNotIn("def ", out)
        self.assertIn("def double", shown[0])

    def test_small_model_during_a_game(self):
        self.game, self.replies = True, [block(self.GOOD)]
        self.ask("write a python function that doubles a number", typed=True)
        self.assertEqual((self.sent()["model"], self.unloaded), (QWEN, []))

    def test_what_counts_as_coding(self):
        for t in ("write me a python script to plot a sine wave", "code up a binary search", "can you make a function that sorts a list",
                  "I need a script that renames files", "do that in python"):
            self.assertTrue(self.brain._wants_code(t), t)
        for t in ("explain this python code", "what does this function do", "open vs code", "write an essay about code", "make it louder",
                  "what's the dress code", "write a paragraph on stellar evolution"):
            self.assertFalse(self.brain._wants_code(t), t)


class SafeRunner(unittest.TestCase):
    def test_blocks_anything_that_reaches_out(self):
        from brain import coder
        for bad in ("import os", "import subprocess", "from socket import *", "open('x')", "eval('1')", "().__class__.__bases__",
                    "import numpy as np\nnp.save('a', 1)", "__import__('os')", "import urllib.request", "from . import x",
                    "import numpy as np\nnp.lib", "import json\njson.dump"):
            self.assertEqual(coder.run(bad)[0], "not run", bad)
        self.assertEqual(coder.run("print(sum(range(5)))"), ("ok", "10"))
        self.assertIn("f(2) == {'a': 4} failed: the left side was 5, the right side was {'a': 4}",
                      coder.run("def f(x):\n    return 5\nassert f(2) == {'a': 4}")[1])
        with mock.patch.object(coder, "SECONDS", 1):
            self.assertIn("still running", coder.run("while True: pass")[1])


class SmallTalk(Base):
    def test_window_is_left_out(self):
        for t in ("hi", "hey iris how are you?", "Thanks!", "How\u2019s it going?", "good morning iris"):
            self.brain.chat(t)
            self.assertIn("[no window]", json.dumps(self.sent()["messages"][-1]), t)
        for t in ("hi, what is this about", "how are you calculating this", "what app am I in"):
            self.brain.chat(t)
            self.assertNotIn("[no window]", json.dumps(self.sent()["messages"][-1]), t)


class CurrentWindow(unittest.TestCase):
    """26 Dec: "hi" got "You're in File Explorer's system tray overflow". He wasn't."""

    def current(self, app, title, hwnd=5):
        from memory import activity
        with mock.patch("tools.window.target", return_value=hwnd), \
             mock.patch.object(activity, "_foreground", return_value=(app, title)), \
             mock.patch.object(activity, "_connect", side_effect=OSError):
            return activity.current()

    def test_windows_itself_is_not_file_explorer(self):
        for title in ("System tray overflow window.", "Program Manager", "Task Switching", ""):
            self.assertEqual(self.current("File Explorer", title), "", title)
        self.assertEqual(self.current("File Explorer", "Downloads - File Explorer"), "File Explorer: Downloads - File Explorer")
        self.assertEqual(self.current("Notepad", "notes.txt"), "Notepad: notes.txt")
        self.assertEqual(self.current("Notepad", "x", hwnd=0), "")

    def test_the_tray_is_never_the_target(self):
        from tools import window
        with mock.patch.object(window, "WIN", True), mock.patch.object(window, "ours", return_value=False), \
             mock.patch.object(window, "usable", return_value=True), mock.patch.object(window, "_last", 0), \
             mock.patch.object(window, "_front", side_effect=[7, 8, 8]), \
             mock.patch.object(window, "_class", side_effect=lambda h: {7: "Notepad", 8: "TopLevelWindowForOverflowXamlIsland"}[h]):
            window.track()
            window.track()
            self.assertEqual(window.target(), 7)


if __name__ == "__main__":
    unittest.main()
