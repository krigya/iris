"""Chat window, shared session, Stop and confirmation tests. No mic, GPU, Ollama or key presses needed:
    python -m unittest tests.test_chat -v"""
import json
import socket
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

import chat_format
import hotkey
import session as sess
import skills
from brain.brain import HANDS
from tests.test_brain import TEXT, TOOL, Base as BrainBase, sse
from tools import confirm, hands


def wait_for(cond, seconds=5.0):
    end = time.perf_counter() + seconds
    while not cond():
        if time.perf_counter() > end:
            raise AssertionError("timed out")
        threading.Event().wait(0.005)


class FakeUI:
    def __init__(self):
        self.events = []

    def __getattr__(self, name):
        return lambda *a: self.events.append((name, *a))

    def of(self, name):
        return [e[1] for e in self.events if e[0] == name]


class FakeSpeaker:
    def __init__(self):
        self.spoken, self.stopped = [], 0

    def speak_stream(self, gen, interruptible=True, on_first_audio=None, cancelled=lambda: False):
        on_first_audio()
        self.spoken.append("".join(gen))

    def stop(self):
        self.stopped += 1


class Base(BrainBase):
    """The real session and the real brain, with a fake model server."""

    def setUp(self):
        super().setUp()
        confirm._pending = None
        self.ui, self.quit, self.slept = FakeUI(), [], []
        self.s = sess.Session(self.ui, on_quit=lambda: self.quit.append(1), on_sleep=self.slept.append)
        self.s.brain, self.s.speaker = self.brain, FakeSpeaker()
        self.s.ready.set()

    def typed(self, text, speak=False):
        n = self.ui.of("busy").count(False)
        self.s.submit(text, speak)
        wait_for(lambda: self.ui.of("busy").count(False) > n)
        return "".join(self.ui.of("reply_piece"))


class Typed(Base):
    def test_reaches_a_skill(self):
        self.assertIn("It's", self.typed("what time is it"))
        self.assertEqual(self.requests, [])                    # no model involved

    def test_reaches_the_brain_and_is_marked_as_read_not_heard(self):
        self.assertEqual(self.typed("tell me a joke"), "Okay.")
        self.assertIn("typed this in the chat window", json.dumps(self.sent()["messages"]))
        self.assertEqual(self.s.speaker.spoken, [])            # text only by default

    def test_same_system_prompt_as_voice(self):
        """A different one would make Ollama re-read everything, slowing the next spoken reply."""
        self.typed("tell me a joke")
        self.s.run("tell me another")
        self.assertEqual(self.sent(0)["system"], self.sent(1)["system"])

    def test_speaker_toggle(self):
        self.typed("tell me a joke", speak=True)
        self.assertEqual(self.s.speaker.spoken, ["Okay."])

    def test_shares_history_with_voice(self):
        self.s.run("my favourite star is Vega")                # spoken
        self.typed("which star did I say")
        self.assertIn("Vega", json.dumps(self.sent()["messages"]))
        self.assertIn(("heard", "my favourite star is Vega", False), self.ui.events)    # shown in the window too

    def test_quit_and_sleep(self):
        self.typed("go to sleep")
        self.assertEqual(self.slept, [True])
        self.typed("shut down")
        wait_for(lambda: self.quit)

    def test_errors_in_plain_words(self):
        self.replies = [404]
        out = self.typed("tell me a joke")
        self.assertIn("isn't installed", out)
        self.assertNotIn("Error", out)


class OddWording(Base):
    """Anything the skills don't recognise: the brain rewords it and the same code does it."""

    def ask(self, command, remote=False):
        from tools.quick import quick_command
        self.replies = [sse([TOOL("quick_command", command=command)], "tool_use"), sse([TEXT("All set.")])]
        self.results = []
        with mock.patch("brain.brain.run_tool", lambda n, a: self.results.append(quick_command(**a)) or self.results[-1]), \
             mock.patch("skills.timers.start") as start, mock.patch("skills.timers.running", return_value=[(1, {})]), \
             mock.patch("skills.media._press") as press:
            self.brain.chat("half a minute on the clock, go", remote=remote)
        return start, press

    def test_does_it(self):
        start, _ = self.ask("set a timer for 30 seconds")
        start.assert_called_once_with(30)

    def test_phone_rules_still_apply(self):
        _, press = self.ask("next song", remote=True)
        press.assert_not_called()
        self.assertIn("from your phone", self.results[0])

    def test_unknown_command_is_not_done(self):
        self.ask("make me a sandwich")
        self.assertTrue(self.results[0].startswith("NOT done"))


class OneAtATime(Base):
    def test_typing_stops_her_and_runs_next(self):
        running, overlap, release = [], [], threading.Event()

        def chat_stream(text, cancel=None, **k):
            overlap.append(len(running))
            running.append(text)
            try:
                yield text
                while text == "first" and not cancel.is_set():
                    release.wait(0.01)
            finally:
                running.remove(text)
        self.s.brain = mock.Mock(chat_stream=chat_stream, last_said=[])
        voice = threading.Thread(target=self.s.run, args=("first",))
        voice.start()
        wait_for(lambda: running)
        self.s.submit("second")
        wait_for(lambda: "second" in self.ui.of("reply_piece"))
        voice.join(5)
        self.assertEqual(overlap, [0, 0])
        self.assertGreaterEqual(self.s.speaker.stopped, 1)


class Stop(Base):
    def test_no_action_after_stop(self):
        self.replies = [sse([TEXT("Let me do that."), TOOL("press_keys", keys="ctrl+s")], "tool_use")]
        self.ui.reply_piece = lambda t: self.s.stop()          # he presses Stop as soon as she starts
        self.s.run("save this", typed=True, speak=False)
        self.assertEqual(self.ran, [])
        self.assertIn("[interrupted]", self.brain.history[-1]["content"])

    def test_no_paste_after_stop(self):
        cancel = threading.Event()
        cancel.set()
        self.replies = [{"id": "m", "type": "message", "role": "assistant", "model": "x", "content": [TEXT("Hi")],
                         "stop_reason": "end_turn", "stop_sequence": None,
                         "usage": {"input_tokens": 1, "output_tokens": 1}}]
        with self.assertRaises(sess.Cancelled):
            list(self.brain.chat_stream("type hello in here", cancel=cancel))
        self.assertEqual(self.pasted, [])


class SlowAnswer(Base):
    def test_says_why(self):
        for loaded, words in ((False, "still loading"), (True, "Still working")):
            hold = threading.Event()

            def chat_stream(text, **k):
                yield "Let me take a look.\n"               # not an answer yet
                hold.wait(3)
                yield "Here."
            self.s.brain = mock.Mock(chat_stream=chat_stream, last_said=[])
            with mock.patch.object(sess, "SLOW_AFTER", 0.05), mock.patch("brain.ollama.loaded", return_value=loaded):
                self.s.submit("what's on my screen")
                wait_for(lambda: any(words in h for h in self.ui.of("hint")))
                hold.set()
                wait_for(lambda: "Here." in self.ui.of("reply_piece"))
                wait_for(lambda: self.ui.of("busy")[-1] is False)
            self.ui.events.clear()

    def test_quiet_when_quick(self):
        with mock.patch.object(sess, "SLOW_AFTER", 0.2):
            self.typed("tell me a joke")
            threading.Event().wait(0.3)
        self.assertEqual(self.ui.of("hint"), [])


class StopARealConnection(unittest.TestCase):
    """A server that starts a reply and then hangs, like a model stuck thinking."""

    def test_stops_quickly(self):
        srv = socket.create_server(("127.0.0.1", 0))
        self.addCleanup(srv.close)

        def serve():
            conn, _ = srv.accept()
            conn.recv(65536)
            first = sse([TEXT("Well, ")]).split("event: content_block_stop")[0]
            conn.sendall(b"HTTP/1.1 200 OK\r\ncontent-type: text/event-stream\r\n\r\n" + first.encode())
            hung.wait(20)
            conn.close()
        hung = threading.Event()
        self.addCleanup(hung.set)
        threading.Thread(target=serve, daemon=True).start()
        import brain.brain as bb
        with mock.patch("config.BASE_URL", f"http://127.0.0.1:{srv.getsockname()[1]}"), mock.patch("config.log"), \
             mock.patch.object(bb, "start_background_indexer"), mock.patch.object(bb.activity, "start_tracker"), \
             mock.patch.object(bb.daily, "start_diary_writer"), mock.patch.object(bb.daily, "log_turn"), mock.patch.object(bb.learn, "start"):
            ui = FakeUI()
            s = sess.Session(ui)
            s.brain, s.speaker = bb.Brain(), FakeSpeaker()
            s.ready.set()
            s.submit("tell me a joke")
            wait_for(lambda: ui.of("reply_piece"))
            t = time.perf_counter()
            s.stop()
            wait_for(lambda: False in ui.of("busy"))
        self.assertLess(time.perf_counter() - t, 1.0)
        self.assertEqual("".join(ui.of("reply_piece")), "Well, ")


class Confirm(Base):
    def setUp(self):
        super().setUp()
        self.keys = []
        for p in (mock.patch.object(hands, "hotkey", self.keys.append), mock.patch.object(hands, "_where", lambda: ("Word", "")),
                  mock.patch.object(hands.window, "target", lambda: 42), mock.patch.object(hands.window, "activate", lambda h=None: True)):
            p.start()
            self.addCleanup(p.stop)

    def ask(self):
        self.replies = [sse([TOOL("press_keys", keys="enter")], "tool_use"), sse([TEXT("Press enter in Word?")])]
        with mock.patch("brain.brain.run_tool", lambda n, a: hands.press_keys(**a)):
            self.typed("could you get enter pressed")

    def test_enter_waits_for_yes(self):
        self.ask()
        self.assertEqual(self.keys, [])
        self.assertEqual(self.ui.of("confirm")[-1], "Press enter in Word?")     # Confirm / Cancel are showing
        self.assertIn("Pressed enter in Word", self.typed("yes"))
        self.assertEqual(self.keys, ["enter"])
        self.assertIsNone(self.ui.of("confirm")[-1])

    def test_said_plainly_it_never_needs_the_model(self):
        out = self.typed("press enter in this window please")
        self.assertEqual((out, self.requests, self.keys), ("Press enter in Word?", [], []))
        self.typed("yes")
        self.typed("Can you hit control s?")
        self.typed("press ctrl+shift+t")
        self.assertEqual(self.keys, ["enter", "ctrl+s", "ctrl+shift+t"])
        self.assertIn("from your phone", self.brain.chat("press ctrl+s", remote=True))
        self.assertEqual(len(self.keys), 3)
        for t in ("press on", "hit the gym", "press a", "press the attack"):
            self.assertIsNone(skills.handle(t), t)

    def test_cancel(self):
        self.ask()
        self.typed("no")
        self.typed("yes")
        self.assertEqual(self.keys, [])

    def test_anything_else_drops_it(self):
        self.ask()
        self.typed("what time is it")
        self.typed("yes")
        self.assertEqual(self.keys, [])

    def test_expires(self):
        self.ask()
        with mock.patch.object(confirm.time, "time", return_value=time.time() + confirm.EXPIRES + 1):
            self.assertIsNone(confirm.answer("yes"))
        self.assertEqual(self.keys, [])

    def test_the_model_cannot_approve_itself(self):
        with self.assertRaises(TypeError):
            hands.press_keys("enter", confirmed=True)
        self.assertEqual(self.keys, [])

    def test_she_always_asks_the_question(self):
        self.replies = [sse([TOOL("press_keys", keys="enter")], "tool_use"), sse([TEXT("Done!")])]
        with mock.patch("brain.brain.run_tool", lambda n, a: hands.press_keys(**a)):
            self.assertIn("Press enter in Word?", self.typed("could you get enter pressed"))

    def test_telegram_rules_unchanged(self):
        for name in sorted(HANDS):
            self.replies = [sse([TOOL(name)], "tool_use"), sse([TEXT("I can't from there.")])]
            self.brain.chat("do the thing", remote=True)
        self.assertEqual((self.ran, self.keys), ([], []))
        self.assertIn("can't control the volume", self.brain.chat("turn the volume down", remote=True))


class Window(unittest.TestCase):
    """The real Tk window, kept hidden."""

    def setUp(self):
        import tkinter as tk
        import chat_window
        self.cw = chat_window
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file = Path(tmp.name) / "ui.json"
        p = mock.patch("config.UI_FILE", self.file)
        p.start()
        self.addCleanup(p.stop)
        self.root = tk.Tk()
        self.root.withdraw()
        self.addCleanup(self.root.destroy)
        self.session = mock.Mock()
        self.chat = chat_window.ChatWindow(self.root, self.session)

    def type(self, text):
        self.chat.entry.insert("1.0", text)
        self.chat._enter(None)

    def test_enter_sends_and_up_recalls(self):
        self.type("  hello ")
        self.session.submit.assert_called_once_with("hello", speak=False)
        self.assertEqual(self.chat.entry.get("1.0", "end").strip(), "")
        self.chat._up(None)
        self.assertEqual(self.chat.entry.get("1.0", "end").strip(), "hello")

    def test_nothing_sent_when_empty(self):
        self.type("   ")
        self.session.submit.assert_not_called()

    def test_buttons(self):
        self.chat.handle("busy", True)
        self.assertEqual(self.chat.send_btn.cget("text"), "Stop")
        self.chat._send_or_stop()
        self.session.stop.assert_called_once()
        self.chat.handle("confirm", "Press enter in Word?")
        self.assertEqual(self.chat.ask_bar.winfo_manager(), "pack")
        self.chat._answer("yes")
        self.session.submit.assert_called_once_with("yes", speak=False)
        self.assertEqual(self.chat.ask_bar.winfo_manager(), "")

    def test_speaker_toggle_is_remembered(self):
        self.chat._toggle_speak()
        self.assertTrue(json.loads(self.file.read_text())["speak"])

    def test_off_screen_position_is_ignored(self):
        self.assertFalse(self.cw.on_a_monitor(-30000, -30000, 420))

    def test_messages_collect_while_hidden(self):
        for kind, val in [("heard", "hi"), ("reply_start", True), ("piece", "Hel"), ("piece", "lo"), ("busy", False)]:
            self.chat.handle(kind, val)
        self.assertEqual([(m.who, m.text) for m in self.chat.messages], [("you", "hi"), ("iris", "Hello")])


    def edit(self, text, keys, at="end-1c"):
        """Real key events on the real text box. | marks the cursor in the result."""
        e = self.chat.entry
        e.delete("1.0", "end")
        e.insert("1.0", text)
        e.mark_set("insert", at)
        for k in keys:
            script = e.bind(k)
            self.assertTrue(script, k)
            e.focus_force()
            e.event_generate(k)
        e.insert("insert", "|")
        return e.get("1.0", "end-1c")

    def test_shortcuts_work_like_other_apps(self):
        self.chat.win.attributes("-alpha", 0.0)            # it needs the keyboard, but needn't be seen
        self.chat.win.deiconify()
        self.chat.win.update()
        E = self.edit
        self.assertEqual(E("open the big file", ["<Control-BackSpace>"]), "open the big |")
        self.assertEqual(E("open the big file", ["<Control-BackSpace>"] * 2), "open the |")
        self.assertEqual(E("it's here, ok", ["<Control-BackSpace>"] * 3), "it's |")
        self.assertEqual(E("one two three", ["<Control-Delete>"], "1.0"), "|two three")
        self.assertEqual(E("one two three", ["<Control-Left>"] * 2), "one |two three")
        self.assertEqual(E("one two three", ["<Control-Right>"], "1.0"), "one |two three")
        self.assertEqual(E("one two three", ["<Control-Shift-Left>", "<Control-Shift-Left>", "<Control-BackSpace>"]), "one |")
        self.assertEqual(E("one two", ["<Control-a>", "<Control-BackSpace>"]), "|")
        self.assertEqual(E("one two", ["<Control-BackSpace>", "<Control-z>"]).replace("|", ""), "one two")
        self.assertEqual(E("one two", ["<Control-k>", "<Control-h>", "<Control-d>"], "1.0"), "|one two")

    def test_bubbles_fit_their_text(self):
        """Once the chat was scrolled, new messages were measured one letter wide, leaving a tall empty bubble."""
        self.chat.win.attributes("-alpha", 0.0)
        self.chat.win.deiconify()
        self.chat.win.update()
        for n in range(12):
            for kind, val in (("heard", f"message number {n} please"), ("reply_start", True),
                              ("piece", "A reply that takes a few lines. " * 8), ("busy", False)):
                self.chat.handle(kind, val)
            self.chat.tick()
            self.chat.win.update()
        line = self.chat.fonts["body"].metrics("linespace")
        self.assertEqual([m.h // line for m in self.chat.messages if m.who == "you"], [1] * 12)
        self.chat.win.geometry("700x500")                  # resizing measures everything again
        self.chat.win.update()
        self.chat._layout(everything=True)
        self.assertEqual([m.h // line for m in self.chat.messages if m.who == "you"], [1] * 12)
        heights = {m.h for m in self.chat.messages if m.who == "iris"}
        self.assertEqual(len(heights), 1, heights)

    def test_pinned_by_default_and_remembered(self):
        self.assertEqual(self.chat.win.attributes("-topmost"), 1)
        self.chat.stay_on_top(False)                       # a full-screen game is in front
        self.assertEqual(self.chat.win.attributes("-topmost"), 0)
        self.chat.stay_on_top(True)
        self.assertEqual(self.chat.win.attributes("-topmost"), 1)
        self.chat._toggle_pin()
        self.assertEqual(self.chat.win.attributes("-topmost"), 0)
        self.assertFalse(json.loads(self.file.read_text())["pin"])


class Icon(unittest.TestCase):
    def test_states_differ_by_shape(self):
        import icon
        shapes = {look: icon.draw(16, look).getchannel("A").tobytes()
                  for look in ("normal", "listening", "muted", "error", "closed")}
        self.assertEqual(len(set(shapes.values())), 5)

    def test_files(self):
        from PIL import Image
        import icon
        folder = Path(__file__).parent.parent / "assets"
        ico = Image.open(folder / "iris.ico")
        self.assertEqual({s[0] for s in ico.info["sizes"]}, {16, 20, 24, 32, 40, 48, 64, 256})
        self.assertEqual(ico.ico.getimage((16, 16)).convert("RGBA").tobytes(), icon.draw(16).tobytes())   # not shrunk
        self.assertEqual(ico.ico.getimage((256, 256)).convert("RGBA").getpixel((0, 0))[3], 0)             # see-through
        self.assertEqual((folder / "iris.svg").read_text(encoding="utf-8"), icon.svg())


class Format(unittest.TestCase):
    def test_maths(self):
        for tex, out in {r"\frac{\hbar^2}{2m}": "ħ²/(2m)", r"x^{2}": "x²", r"\Delta x": "Δx", r"\frac{a+b}{c}": "(a+b)/c",
                         r"10^{-9}": "10⁻⁹", r"\sqrt{x+1}": "√(x+1)", r"2 \times 3": "2 × 3"}.items():
            self.assertEqual(chat_format.maths(tex), out)

    def test_markdown(self):
        r = chat_format.render("It costs $5 and $10.\n**Big** `x`\n```python\na = 1\n```")
        self.assertIn(("It costs $5 and $10.", ()), r)
        self.assertIn(("Big", ("bold",)), r)
        self.assertIn(("a = 1", ("block",)), r)

    def test_hotkey(self):
        self.assertEqual(hotkey.parse("Ctrl+Alt+I"), (3, 0x49))
        for bad in ("i", "ctrl+", "ctrl+banana", "foo+i"):
            self.assertIsNone(hotkey.parse(bad), bad)


if __name__ == "__main__":
    unittest.main()
