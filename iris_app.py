"""Iris without the terminal: a tray icon + a floating orb with live subtitles.
Run hidden with:  .venv\\Scripts\\pythonw.exe iris_app.py   (or the 'Iris' shortcut from install_iris.py)"""
import ctypes
import math
import os
import queue
import socket
import subprocess
import sys
import threading
import time
import traceback
from datetime import datetime

import config
import hotkey
import icon as art
import palette
from tools import screen, window  # noqa: F401  (screen sets DPI awareness before any window is created)

RESTING = ("idle", "asleep", "no mic")
LOG = config.MEMORY_DIR / "iris.log"
KEY = "#010203"                      # this colour becomes see-through
W, H = 820, 230                      # overlay size
ORB = 120                            # the orb's own little window, the only part that takes clicks
LINGER = 4.0                         # seconds the subtitles stay after she finishes
COLOURS = {"loading": palette.GREY, "idle": palette.INDIGO, "listening": palette.CYAN, "thinking": palette.VIOLET,
           "speaking": palette.CYAN, "asleep": "#5a5f68", "no mic": "#5a5f68", "error": palette.AMBER}
ICON = config.ROOT / "assets" / "iris.ico"


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def _shade(hex_colour, k):
    """Darken a colour by factor k (0-1)."""
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (max(int(r * k), 2), max(int(g * k), 2), max(int(b * k), 4))


class OverlayUI:
    """Thread-safe: any thread calls these methods; the Tk thread draws."""

    def __init__(self):
        self.q = queue.Queue()

    def state(self, name):
        self.q.put(("state", name))

    def heard(self, text, typed=False):
        self.q.put(("heard", (text, typed)))

    def reply_start(self, typed=False):
        self.q.put(("reply_start", typed))

    def busy(self, on):
        self.q.put(("busy", on))

    def confirm(self, question):
        self.q.put(("confirm", question))

    def notice(self, text):
        self.q.put(("notice", text))

    def hint(self, text):
        self.q.put(("hint", text))

    def open_chat(self):
        self.q.put(("open_chat", None))

    def reply_piece(self, text):
        self.q.put(("piece", text))

    def log(self, msg):
        log(msg)


class Overlay:
    def __init__(self, ui: OverlayUI, tray_update, session):
        import tkinter as tk
        from chat_window import ChatWindow
        self.tk, self.ui, self.tray_update = tk, ui, tray_update
        self.root = root = tk.Tk()
        if sys.platform == "win32" and ICON.exists():
            root.iconbitmap(default=str(ICON))               # title bar and taskbar, for every window
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.config(bg=KEY)
        root.attributes("-transparentcolor", KEY)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{W}x{H}+{(sw - W) // 2}+{sh - H - 60}")

        # Two windows: the subtitles let clicks through, the orb doesn't (its see-through corners still do).
        tk.Frame(root, width=W, height=ORB, bg=KEY).pack()
        self.orb = orb = tk.Toplevel(root, bg=KEY)
        orb.overrideredirect(True)
        orb.attributes("-topmost", True)
        orb.attributes("-transparentcolor", KEY)
        orb.geometry(f"{ORB}x{ORB}+{(sw - ORB) // 2}+{sh - H - 60}")
        self.canvas = tk.Canvas(orb, width=ORB, height=ORB, bg=KEY, highlightthickness=0, cursor="hand2")
        self.canvas.pack()
        self.canvas.bind("<Button-1>", lambda e: self.chat.show())
        self.chat = ChatWindow(root, session)
        self.you_lbl = tk.Label(root, text="", fg="#aab0bb", bg=KEY, font=("Segoe UI", 11, "italic"),
                                wraplength=W - 60, justify="center")
        self.you_lbl.pack()
        self.reply_lbl = tk.Label(root, text="", fg="white", bg=KEY, font=("Segoe UI", 13),
                                  wraplength=W - 60, justify="center")
        self.reply_lbl.pack(pady=(4, 0))

        self.state, self.you, self.reply = "loading", "", ""
        self.show_until, self.shown = time.time() + 3600, True
        self.typed, self.orb_alpha, self.frame = False, None, 0
        root.update_idletasks()
        self._click_through(root, 0x20)
        self._click_through(orb, 0)
        window.own("subtitles", int(root.wm_frame(), 16))
        window.own("orb", int(orb.wm_frame(), 16))
        root.after(33, self.tick)

    @staticmethod
    def _click_through(win, transparent):
        """Never takes focus and is hidden from alt-tab. transparent=0x20: clicks pass through it too."""
        if sys.platform != "win32":
            return
        hwnd = int(win.wm_frame(), 16)
        u = ctypes.windll.user32
        style = u.GetWindowLongW(hwnd, -20)
        u.SetWindowLongW(hwnd, -20, style | 0x80000 | transparent | 0x80 | 0x08000000)

    def _set_label(self, lbl, text):
        lbl.config(text=text, bg="#14161c" if text else KEY, padx=12 if text else 0, pady=4 if text else 0)

    def tick(self):
        try:
            self._tick()
        except Exception:
            log(traceback.format_exc())                 # one bad frame mustn't freeze the orb and the chat
        self.root.after(33, self.tick)

    def _tick(self):
        now = time.time()
        window.track()
        while not self.ui.q.empty():
            kind, val = self.ui.q.get()
            if kind == "open_chat":
                self.chat.show()
                continue
            if kind == "heard":
                val, self.typed = val
            elif kind == "reply_start":
                self.typed = val
            self.chat.handle(kind, val)
            if kind == "state":
                if val in RESTING and self.state not in RESTING:
                    self.show_until = now + LINGER          # subtitles linger after she finishes
                elif val not in RESTING:
                    self.show_until = now + 3600
                self.state = val
                self.tray_update(val)
            elif kind == "notice":
                if not window.full_screen() and not self.chat.visible:
                    self.chat.show(focus=False)
            elif self.typed:
                pass                                        # typed chat stays in the chat window
            elif kind == "heard":
                self.you, self.reply = f"“{val}”", ""
            elif kind == "reply_start":
                self.reply = ""
            elif kind == "piece":
                self.reply += val

        visible = now < self.show_until
        if visible != self.shown:
            self.root.attributes("-alpha", 0.96 if visible else 0.0)
            self.shown = visible
            if not visible:
                self.you = self.reply = ""

        self._set_label(self.you_lbl, self.you)
        text = " ".join(self.reply.split())
        self._set_label(self.reply_lbl, ("…" + text[-260:]) if len(text) > 260 else text)

        self.frame += 1
        if self.frame % 15 == 1:                            # twice a second is plenty for this
            self.hidden = window.full_screen()
            self.chat.stay_on_top(not self.hidden)
        alpha = 0.96 if visible else 0.0 if self.hidden else 0.55
        if alpha != self.orb_alpha:
            self.orb.attributes("-alpha", alpha)
            self.orb_alpha = alpha
        if visible or (alpha and self.frame % 3 == 0):      # calmer when idle, nothing when hidden
            self._draw_orb(now)
        self.chat.tick()

    def _draw_orb(self, t):
        c = self.canvas
        c.delete("all")
        colour = COLOURS.get(self.state, palette.INDIGO)
        cx, cy, r = ORB // 2, 60, 30
        if self.state == "listening" or self.state == "idle":
            r += 3 * math.sin(t * 3)
        elif self.state == "speaking":
            r += 6 * abs(math.sin(t * 9)) + 3 * abs(math.sin(t * 23))
        elif self.state == "loading":
            r += 2 * math.sin(t * 2)
        for i, k in enumerate((0.15, 0.25, 0.4, 0.6)):             # outer glow, dark -> bright
            g = r + (4 - i) * 6
            c.create_oval(cx - g, cy - g, cx + g, cy + g, fill=_shade(colour, k), outline="")
        c.create_oval(cx - r, cy - r, cx + r, cy + r, fill=colour, outline="")
        c.create_oval(cx - r * 0.45, cy - r * 0.55, cx + r * 0.1, cy - r * 0.05, fill=_shade("#ffffff", 0.95),
                      outline="")                                    # highlight
        if self.state == "thinking":                                 # orbiting dots
            for j in range(3):
                a = t * 4 + j * 2.09
                x, y = cx + (r + 14) * math.cos(a), cy + (r + 14) * math.sin(a)
                c.create_oval(x - 4, y - 4, x + 4, y + 4, fill="#e6d9ff", outline="")


def version() -> str:
    """'26 Dec 01:35 (92ee627)': the last saved change, so he can see which version is running."""
    try:
        out = subprocess.run(["git", "log", "-1", "--format=%cd (%h)", "--date=format:%d %b %H:%M"], cwd=config.ROOT,
                             capture_output=True, text=True, timeout=3, creationflags=0x08000000 if sys.platform == "win32" else 0)
        return out.stdout.strip() or "unknown"
    except (OSError, subprocess.SubprocessError):
        return "unknown"


def make_tray(on_chat, on_sleep_toggle, on_quit):
    import pystray
    running = version()
    log(f"[version] {running}")
    # the size Windows will show, so it uses the version drawn for that size
    size = ctypes.windll.user32.GetSystemMetrics(49) if sys.platform == "win32" else 32

    menu = pystray.Menu(
        pystray.MenuItem("Chat", lambda: on_chat(), default=True),
        pystray.MenuItem("Sleep / Wake", lambda: on_sleep_toggle()),
        pystray.MenuItem("Open log", lambda: os.startfile(LOG)),
        pystray.MenuItem(f"Version: {running}", None, enabled=False),
        pystray.MenuItem("Quit Iris", lambda: on_quit()),
    )
    icon = pystray.Icon("Iris", art.for_state("loading", size), "Iris", menu)
    icon.run_detached()
    last = {"s": None}

    def update(state):
        if state != last["s"]:
            last["s"] = state
            icon.icon = art.for_state(state, size)
            icon.title = f"Iris - {state}"
    return icon, update


def shutdown():
    """Quit Iris and unload the brain from the GPU (like `ollama stop`). Safe to call twice."""
    try:
        from brain.ollama import unload_models
        unload_models()
    finally:
        os._exit(0)


def main():
    # only one Iris at a time
    lock = socket.socket()
    try:
        lock.bind(("127.0.0.1", 47822))
    except OSError:
        return

    if sys.platform == "win32":                              # or the taskbar groups her with Python, with its icon
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Iris.Assistant")

    from voice.loop import VoiceLoop
    ui = OverlayUI()
    loop = VoiceLoop(ui)

    def quit_all():
        log("quit")
        shutdown()

    def toggle_sleep():
        if loop.session.ready.is_set():
            loop.set_asleep(not loop.asleep, announce=False)

    icon, tray_update = make_tray(ui.open_chat, toggle_sleep, quit_all)
    loop.session.on_quit = quit_all
    hotkey.listen(config.CHAT_HOTKEY, ui.open_chat)

    def voice_thread():
        try:
            loop.setup()
            loop.run()
        except Exception:
            log(traceback.format_exc())
            ui.state("error")
            ui.notice("Something went wrong, so I have to close. Right-click the tray icon and choose Open log.")
            time.sleep(8)
        shutdown()

    threading.Thread(target=voice_thread, daemon=True).start()
    Overlay(ui, tray_update, loop.session).root.mainloop()


if __name__ == "__main__":
    main()
