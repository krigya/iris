"""The chat window (Tkinter, same as the orb). Everything here runs on the Tk thread: it's fed from the UI
queue by iris_app.Overlay, and only ever calls the session's non-blocking submit() and stop()."""
import ctypes
import json
import sys
import tkinter as tk
from tkinter import font as tkfont

import chat_edit
import config
from chat_format import render
from memory.activity import CHAT_TITLE
from tools import confirm, window

BG, PANEL, BUBBLE, FIELD = "#0f1118", "#151824", "#2a3166", "#1b1f2e"
TEXT, DIM, ACCENT, AMBER = "#e8eaf2", "#8b91a5", "#4cc9f0", "#ffb547"
STATE_TEXT = {"loading": "starting up", "asleep": "sleeping"}
STATE_COLOUR = {"listening": "#4cc9f0", "thinking": "#a78bfa", "speaking": "#2ee6d6", "idle": "#5b6cff",
                "no mic": "#8a8f98", "asleep": "#5a5f68", "loading": "#8a8f98", "error": AMBER}
MAX_MESSAGES = 150
STYLES = ("bold", "italic", "code", "maths", "display", "heading", "bullet", "dim", "block")


def load_settings() -> dict:
    try:
        return json.loads(config.UI_FILE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_settings(**changes):
    try:
        config.UI_FILE.write_text(json.dumps({**load_settings(), **changes}), encoding="utf-8")
    except OSError as e:
        config.log(f"[chat] couldn't save settings: {e}")


def on_a_monitor(x: int, y: int, w: int) -> bool:
    """Is the middle of the title bar on a monitor that's still connected?"""
    if sys.platform != "win32":
        return True
    from ctypes import wintypes
    fn = ctypes.windll.user32.MonitorFromPoint
    fn.argtypes, fn.restype = [wintypes.POINT, wintypes.DWORD], ctypes.c_void_p
    return bool(fn(wintypes.POINT(x + w // 2, y + 20), 0))


class Message:
    def __init__(self, who: str, text: str = ""):
        self.who, self.text = who, text              # "you" | "iris" | "note"
        self.box = self.shape = None
        self.dirty = True


class ChatWindow:
    def __init__(self, root, session):
        self.root, self.session = root, session
        self.messages: list[Message] = []
        self.state, self.busy, self.question = "loading", False, None
        self.sent, self.recall = [], None
        self.reply: Message | None = None
        self.streaming = False
        self.settings = load_settings()
        self.win = w = tk.Toplevel(root, bg=BG)
        w.withdraw()
        w.title(CHAT_TITLE)
        w.protocol("WM_DELETE_WINDOW", self.hide)
        self.scale = 0.0
        self.fonts = {n: tkfont.Font(root=root, family=f, weight=b, slant=s) for n, f, b, s in (
            ("body", "Segoe UI", "normal", "roman"), ("bold", "Segoe UI", "bold", "roman"),
            ("italic", "Segoe UI", "normal", "italic"), ("heading", "Segoe UI", "bold", "roman"),
            ("small", "Segoe UI", "normal", "roman"), ("code", "Consolas", "normal", "roman"),
            ("maths", "Cambria Math", "normal", "roman"), ("display", "Cambria Math", "normal", "roman"))}
        # Cambria Math has enormous line spacing in Tk, so use its text sibling
        for n in ("maths", "display"):
            self.fonts[n].config(family="Cambria")
        self._build()
        self._rescale()
        self._place()
        w.bind("<Configure>", self._resized)
        w.bind("<Escape>", lambda e: self.hide())
        self._resize_job = None

    # ---------- layout ----------
    def px(self, n: float) -> int:
        return round(n * self.scale)

    def _button(self, parent, text, command, bg=FIELD, fg=TEXT):
        return tk.Button(parent, text=text, command=command, bg=bg, fg=fg, activebackground=BUBBLE,
                         activeforeground=TEXT, relief="flat", bd=0, font=self.fonts["small"], cursor="hand2",
                         highlightthickness=0, takefocus=0, padx=10, pady=4)

    def _build(self):
        w = self.win
        self.header = h = tk.Frame(w, bg=PANEL)
        h.pack(fill="x")
        self.dot = tk.Canvas(h, bg=PANEL, highlightthickness=0)
        self.dot.pack(side="left")
        tk.Label(h, text="Iris", bg=PANEL, fg=TEXT, font=self.fonts["bold"]).pack(side="left")
        self.state_lbl = tk.Label(h, bg=PANEL, fg=DIM, font=self.fonts["small"])
        self.state_lbl.pack(side="left", padx=8)
        self.speak_btn = self._button(h, "", self._toggle_speak, bg=PANEL)
        self.speak_btn.pack(side="right", padx=(0, 10))
        self.pin_btn = self._button(h, "", self._toggle_pin, bg=PANEL)
        self.pin_btn.pack(side="right")
        self._show_pin()

        self.bottom = b = tk.Frame(w, bg=BG)
        b.pack(side="bottom", fill="x")
        self.send_btn = self._button(b, "Send", self._send_or_stop, bg=BUBBLE)
        self.send_btn.pack(side="right", anchor="s")
        self.entry = e = tk.Text(b, height=1, wrap="word", bg=FIELD, fg=TEXT, insertbackground=ACCENT, relief="flat",
                                 bd=0, highlightthickness=0, font=self.fonts["body"], undo=True)
        e.pack(side="left", fill="x", expand=True)
        chat_edit.setup(e)
        e.bind("<Return>", self._enter)
        e.bind("<KP_Enter>", self._enter)
        e.bind("<Shift-Return>", lambda ev: None)     # a new line, as normal
        e.bind("<Up>", self._up)
        e.bind("<KeyRelease>", lambda ev: self._fit_entry())

        self.ask_bar = a = tk.Frame(w, bg=PANEL)       # shown only when she needs a yes
        self.ask_lbl = tk.Label(a, bg=PANEL, fg=AMBER, font=self.fonts["small"], anchor="w", justify="left")
        self.ask_lbl.pack(side="left", fill="x", expand=True, padx=12)
        self._button(a, "Cancel", lambda: self._answer("no")).pack(side="right", padx=(4, 12), pady=8)
        self._button(a, "Confirm", lambda: self._answer("yes"), bg=AMBER, fg="#1b1300").pack(side="right", pady=8)

        self.bar = tk.Scrollbar(w, orient="vertical")
        self.view = c = tk.Canvas(w, bg=BG, highlightthickness=0, yscrollcommand=self._scrolled)
        self.bar.config(command=c.yview)
        c.pack(fill="both", expand=True)
        c.bind("<MouseWheel>", self._wheel)
        self._show_speak()

    def _rescale(self):
        """Fonts and gaps for the monitor the window is on (100%, 150%, 200%...)."""
        dpi = 96
        if sys.platform == "win32":
            try:
                dpi = ctypes.windll.user32.GetDpiForWindow(ctypes.c_void_p(int(self.win.wm_frame(), 16))) or 96
            except (AttributeError, ValueError):
                pass
        if dpi / 96 == self.scale:
            return False
        self.scale = dpi / 96
        for n, size in (("body", 15), ("bold", 15), ("italic", 15), ("heading", 18), ("small", 13), ("code", 14),
                        ("maths", 17), ("display", 19)):
            self.fonts[n].config(size=-self.px(size))   # negative = pixels
        s = self.px(22)
        self.dot.config(width=s, height=s)
        self.dot.pack_configure(padx=(self.px(14), self.px(8)), pady=self.px(12))
        self.bottom.pack_configure(padx=self.px(14), pady=self.px(14))
        self.entry.config(padx=self.px(12), pady=self.px(9))
        self.send_btn.config(padx=self.px(14), pady=self.px(8))
        self.send_btn.pack_configure(padx=(self.px(8), 0))
        self.win.minsize(self.px(320), self.px(360))
        self._draw_header()
        return True

    def _place(self):
        g = self.settings.get("chat", {})
        w, h = g.get("w", self.px(420)), g.get("h", self.px(600))
        x, y = g.get("x"), g.get("y")
        if x is None or not on_a_monitor(x, y, w):       # first time, or that monitor has gone
            x = self.win.winfo_screenwidth() - w - self.px(40)
            y = max(self.win.winfo_screenheight() - h - self.px(110), 0)
        self.win.geometry(f"{w}x{h}+{x}+{y}")

    def _frame_style(self):
        """Dark title bar and rounded corners (Windows 11)."""
        if sys.platform == "win32":
            hwnd = ctypes.c_void_p(int(self.win.wm_frame(), 16))
            for attr, val in ((20, 1), (33, 2)):
                ctypes.windll.dwmapi.DwmSetWindowAttribute(hwnd, attr, ctypes.byref(ctypes.c_int(val)), 4)

    # ---------- show and hide ----------
    @property
    def visible(self) -> bool:
        return self.win.state() != "withdrawn"

    def show(self, focus: bool = True):
        """focus=False: appear without taking the keyboard from whatever he's doing."""
        if not self.visible:
            self._place()
            if not focus and sys.platform == "win32":
                self.win.attributes("-alpha", 0.0)
                front = ctypes.windll.user32.GetForegroundWindow()
                self.win.deiconify()
                self.win.update_idletasks()
                if front:
                    ctypes.windll.user32.SetForegroundWindow(ctypes.c_void_p(front))
                self.win.attributes("-alpha", 1.0)
            else:
                self.win.deiconify()
            self._frame_style()
            window.own("chat", int(self.win.wm_frame(), 16))
        elif self.win.state() == "iconic" and focus:
            self.win.deiconify()
        if focus:
            self.win.lift()
            self.win.focus_force()
            self.entry.focus_set()
        self._layout(everything=True)

    def hide(self):
        self._remember_place()
        self.win.withdraw()

    def _remember_place(self):
        if self.visible and self.win.state() == "normal":
            g = {"w": self.win.winfo_width(), "h": self.win.winfo_height(), "x": self.win.winfo_x(), "y": self.win.winfo_y()}
            if g != self.settings.get("chat"):
                self.settings["chat"] = g
                save_settings(chat=g)

    # ---------- his side ----------
    def _enter(self, event):
        self._send()
        return "break"

    def _send_or_stop(self):
        if self.busy and not self.entry.get("1.0", "end").strip():
            self.session.stop()
        else:
            self._send()

    def _send(self):
        text = self.entry.get("1.0", "end").strip()
        if not text:
            return
        self.entry.delete("1.0", "end")
        self._fit_entry()
        self.sent.append(text)
        self.recall = None
        self._submit(text)

    def _submit(self, text):
        self.set_state("thinking" if self.session.ready.is_set() else "loading")
        self.session.submit(text, speak=bool(self.settings.get("speak")))

    def _answer(self, word):
        self.set_question(None)
        self._submit(word)

    def _up(self, event):
        """Up in an empty box (or while recalling) brings back what he sent before."""
        now = self.entry.get("1.0", "end").strip()
        if not self.sent or (now and self.recall is None):
            return None
        self.recall = max(0, (len(self.sent) if self.recall is None else self.recall) - 1)
        self.entry.delete("1.0", "end")
        self.entry.insert("1.0", self.sent[self.recall])
        self._fit_entry()
        return "break"

    def _fit_entry(self):
        lines = self.entry.count("1.0", "end", "displaylines")
        lines = lines[0] if isinstance(lines, tuple) else lines
        self.entry.config(height=min(max(lines or 1, 1), 6))
        if not self.entry.get("1.0", "end").strip():
            self.recall = None

    def _toggle_speak(self):
        self.settings["speak"] = not self.settings.get("speak")
        save_settings(speak=self.settings["speak"])
        self._show_speak()

    @property
    def pinned(self) -> bool:
        return self.settings.get("pin", True)

    def _toggle_pin(self):
        self.settings["pin"] = not self.pinned
        save_settings(pin=self.settings["pin"])
        self._show_pin()

    def _show_pin(self):
        self.pin_btn.config(text="Pin: on" if self.pinned else "Pin: off", fg=ACCENT if self.pinned else DIM)
        self.stay_on_top(True)

    def stay_on_top(self, allowed: bool):
        """Above other windows while pinned, except over a full-screen game or video."""
        want = self.pinned and allowed
        if want != getattr(self, "_on_top", None):
            self._on_top = want
            self.win.attributes("-topmost", want)

    def _show_speak(self):
        on = bool(self.settings.get("speak"))
        self.speak_btn.config(text="Speak: on" if on else "Speak: off", fg=ACCENT if on else DIM)

    # ---------- her side (called by the overlay as events arrive) ----------
    def handle(self, kind, val):
        if kind == "state":
            self.set_state(val)
        elif kind == "heard":
            self._add(Message("you", val))
            self.reply = None
        elif kind == "reply_start":
            self.reply, self.streaming = Message("iris"), True
        elif kind == "piece":
            if self.reply is None:
                self.reply = Message("iris")
            if self.reply not in self.messages:
                self._add(self.reply)
            self.reply.text += val
            self.reply.dirty = True
        elif kind == "busy":
            self.busy = val
            self.send_btn.config(text="Stop" if val else "Send")
            if not val:
                self.streaming = False
                if self.reply:
                    self.reply.dirty = True             # code blocks get their copy buttons now
        elif kind == "hint":                             # like a notice, but never opens the window
            self._add(Message("note", val))
        elif kind == "notice":
            self._add(Message("note", val))
        elif kind == "confirm":
            self.set_question(val)

    def set_state(self, state):
        self.state = state
        self._draw_header()

    def set_question(self, question):
        self.question = question
        if question:
            self.ask_lbl.config(text=question)
            self.ask_bar.pack(side="bottom", fill="x", before=self.view)
        else:
            self.ask_bar.pack_forget()

    def _draw_header(self):
        self.state_lbl.config(text=STATE_TEXT.get(self.state, self.state))
        c, s = self.dot, self.px(22)
        c.delete("all")
        colour, m, t = STATE_COLOUR.get(self.state, ACCENT), self.px(3), max(self.px(3), 2)
        c.create_oval(m, m, s - m, s - m, outline=colour, width=t)
        if self.state == "no mic":
            c.create_line(m, s - m, s - m, m, fill=colour, width=t)

    def tick(self):
        """Once per UI frame: draw what changed, and nothing at all while hidden."""
        if self.question and not confirm.pending():      # he waited too long
            self.set_question(None)
        if self.visible and any(m.dirty for m in self.messages[-4:]):
            self._layout()

    # ---------- drawing messages ----------
    def _add(self, msg):
        self.messages.append(msg)
        while len(self.messages) > MAX_MESSAGES:
            old = self.messages.pop(0)
            if old.box:
                old.box.destroy()
                self.view.delete(old.box_id)
                if old.shape:
                    self.view.delete(old.shape)

    def _make_box(self, msg):
        bg = {"you": BUBBLE}.get(msg.who, BG)
        t = tk.Text(self.view, wrap="word", bg=bg, fg=DIM if msg.who == "note" else TEXT, relief="flat", bd=0,
                    highlightthickness=0, font=self.fonts["small" if msg.who == "note" else "body"], cursor="arrow",
                    height=1, width=1, padx=0, pady=0, spacing1=0, spacing3=self.px(3), selectbackground="#3c4796",
                    insertwidth=0)
        for name in ("bold", "italic", "code", "maths", "display", "heading"):
            t.tag_config(name, font=self.fonts[name])
        t.tag_config("code", background=FIELD)
        t.tag_config("dim", foreground=DIM)
        t.tag_config("display", justify="center", spacing1=self.px(6), spacing3=self.px(6))
        t.tag_config("bullet", lmargin1=self.px(6), lmargin2=self.px(22))
        t.tag_config("block", font=self.fonts["code"], background=FIELD, lmargin1=self.px(10), lmargin2=self.px(10),
                     wrap="char")
        t.tag_config("note", justify="center")
        t.bind("<MouseWheel>", self._wheel)
        t.bind("<Button-1>", lambda e: t.focus_set())    # so Ctrl+C copies the selection
        t.bind("<Key>", self._key_in_message)
        msg.box, msg.box_id = t, self.view.create_window(0, 0, window=t, anchor="nw")

    def _key_in_message(self, event):
        """Messages are read-only. Copying works; anything he types goes to the text box."""
        key = event.keysym.lower()
        if event.state & 0x4 and not event.state & 0x20000:       # Ctrl, but not AltGr
            if key == "v":
                self.entry.focus_set()
                self.entry.event_generate("<<Paste>>")
            elif key == "a":
                event.widget.tag_add("sel", "1.0", "end-1c")
            return None if key in ("c", "insert") else "break"
        if key in ("up", "down", "left", "right", "prior", "next", "home", "end", "escape", "shift_l", "shift_r"):
            return None
        if event.char and event.char.isprintable():
            self.entry.focus_set()
            self.entry.insert("insert", event.char)
        return "break"

    def _fill(self, msg):
        t = msg.box
        t.delete("1.0", "end")
        if msg.who != "iris":
            t.insert("end", msg.text, ("note",) if msg.who == "note" else ())
            return
        done = not (self.streaming and msg is self.reply)
        for text, styles in render(msg.text):
            if styles == ("block",):
                if t.index("end-1c") != "1.0" and t.get("end-2c") != "\n":
                    t.insert("end", "\n")
                t.insert("end", text + "\n", styles)
                if done:
                    b = self._button(t, "Copy", None)
                    b.config(command=lambda b=b, code=text: self._copy(b, code))
                    t.window_create("end", window=b)
                    t.insert("end", "\n")
            else:
                t.insert("end", text, styles)

    def _copy(self, button, code):
        self.win.clipboard_clear()
        self.win.clipboard_append(code)
        button.config(text="Copied")
        self.win.after(1500, lambda: button.winfo_exists() and button.config(text="Copy"))

    def _layout(self, everything=False):
        c = self.view
        self.win.update_idletasks()
        width = c.winfo_width()
        if width < 50:
            return
        at_end = c.yview()[1] > 0.98 or not c.find_all()
        side, pad, gap = self.px(16), self.px(12), self.px(16)
        y = gap
        for msg in self.messages:
            changed = msg.dirty or everything
            if msg.box is None:
                self._make_box(msg)
            if msg.dirty:
                self._fill(msg)
            if changed:
                full = width - 2 * side
                msg.w = full
                if msg.who == "you":                     # as wide as its longest line, up to 80%
                    longest = max(self.fonts["body"].measure(ln) for ln in msg.text.split("\n"))
                    msg.w = min(longest + 4, int(full * 0.8) - 2 * pad)
                c.itemconfig(msg.box_id, width=msg.w)
                msg.box.update_idletasks()
                h = msg.box.count("1.0", "end", "update", "ypixels")
                msg.h = max((h[0] if isinstance(h, tuple) else h) or 0, self.fonts["body"].metrics("linespace"))
                c.itemconfig(msg.box_id, height=msg.h)
            if msg.who == "you":
                x0 = width - side - msg.w - 2 * pad
                c.coords(msg.box_id, x0 + pad, y + self.px(8))
                if msg.shape:
                    c.delete(msg.shape)
                msg.shape = self._bubble(x0, y, width - side, y + msg.h + self.px(14))
                y += msg.h + self.px(14) + gap
            else:
                c.coords(msg.box_id, side, y)
                y += msg.h + gap
            msg.dirty = False
        c.config(scrollregion=(0, 0, width, max(y, c.winfo_height())))
        if at_end or self.streaming and at_end:
            c.yview_moveto(1.0)

    def _bubble(self, x0, y0, x1, y1):
        r = min(self.px(14), (y1 - y0) // 2)
        # straight-edge points are doubled so only the corners get smoothed
        pts = (x0 + r, y0, x0 + r, y0, x1 - r, y0, x1 - r, y0, x1, y0, x1, y0 + r, x1, y0 + r, x1, y1 - r, x1, y1 - r,
               x1, y1, x1 - r, y1, x1 - r, y1, x0 + r, y1, x0 + r, y1, x0, y1, x0, y1 - r, x0, y1 - r, x0, y0 + r,
               x0, y0 + r, x0, y0)
        i = self.view.create_polygon(pts, smooth=True, fill=BUBBLE)
        self.view.tag_lower(i)
        return i

    def _scrolled(self, lo, hi):
        self.bar.set(lo, hi)

    def _wheel(self, event):
        if self.view.yview() != (0.0, 1.0):
            self.view.yview_scroll(int(-event.delta / 120) * 3, "units")
        return "break"

    def _resized(self, event):
        if event.widget is not self.win:
            return
        if self._resize_job:
            self.win.after_cancel(self._resize_job)
        self._resize_job = self.win.after(120, self._settle)

    def _settle(self):
        self._resize_job = None
        if self.visible:
            self._rescale()
            self._layout(everything=True)
            self._remember_place()
