"""Iris without the terminal: a tray icon + a floating orb with live subtitles.
Run hidden with:  .venv\\Scripts\\pythonw.exe iris_app.py   (or the 'Iris' shortcut from install_iris.py)"""
import ctypes
import math
import os
import queue
import socket
import sys
import threading
import time
import traceback
from datetime import datetime

import config
from tools import screen  # noqa: F401  (sets DPI awareness before any window is created)

LOG = config.MEMORY_DIR / "iris.log"
KEY = "#010203"                      # this colour becomes see-through
W, H = 820, 230                      # overlay size
LINGER = 4.0                         # seconds the orb stays after she finishes
COLOURS = {"loading": "#8a8f98", "idle": "#3ea6ff", "listening": "#3ea6ff", "thinking": "#a970ff",
           "speaking": "#2ee6d6", "asleep": "#5a5f68", "error": "#ff5a5a"}


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


def _shade(hex_colour, k):
    """Darken a colour by factor k (0-1)."""
    r, g, b = (int(hex_colour[i:i + 2], 16) for i in (1, 3, 5))
    return "#%02x%02x%02x" % (max(int(r * k), 2), max(int(g * k), 2), max(int(b * k), 4))


class OverlayUI:
    """Thread-safe: the voice loop calls these methods; the Tk thread draws."""

    def __init__(self):
        self.q = queue.Queue()

    def state(self, name):
        self.q.put(("state", name))

    def heard(self, text):
        self.q.put(("heard", text))

    def reply_start(self):
        self.q.put(("reply_start", None))

    def reply_piece(self, text):
        self.q.put(("piece", text))

    def log(self, msg):
        log(msg)


class Overlay:
    def __init__(self, ui: OverlayUI, tray_update):
        import tkinter as tk
        self.tk, self.ui, self.tray_update = tk, ui, tray_update
        self.root = root = tk.Tk()
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.config(bg=KEY)
        root.attributes("-transparentcolor", KEY)
        sw, sh = root.winfo_screenwidth(), root.winfo_screenheight()
        root.geometry(f"{W}x{H}+{(sw - W) // 2}+{sh - H - 60}")

        self.canvas = tk.Canvas(root, width=W, height=120, bg=KEY, highlightthickness=0)
        self.canvas.pack()
        self.you_lbl = tk.Label(root, text="", fg="#aab0bb", bg=KEY, font=("Segoe UI", 11, "italic"),
                                wraplength=W - 60, justify="center")
        self.you_lbl.pack()
        self.reply_lbl = tk.Label(root, text="", fg="white", bg=KEY, font=("Segoe UI", 13),
                                  wraplength=W - 60, justify="center")
        self.reply_lbl.pack(pady=(4, 0))

        self.state, self.you, self.reply = "loading", "", ""
        self.show_until, self.shown = time.time() + 3600, True
        root.update_idletasks()
        self._click_through()
        root.after(33, self.tick)

    def _click_through(self):
        """Clicks pass through the overlay, it never takes focus, and it's hidden from alt-tab."""
        if sys.platform != "win32":
            return
        hwnd = int(self.root.wm_frame(), 16)
        u = ctypes.windll.user32
        style = u.GetWindowLongW(hwnd, -20)
        u.SetWindowLongW(hwnd, -20, style | 0x80000 | 0x20 | 0x80 | 0x08000000)

    def _set_label(self, lbl, text):
        lbl.config(text=text, bg="#14161c" if text else KEY, padx=12 if text else 0, pady=4 if text else 0)

    def tick(self):
        now = time.time()
        while not self.ui.q.empty():
            kind, val = self.ui.q.get()
            if kind == "state":
                if val in ("idle", "asleep") and self.state in ("speaking", "thinking", "listening"):
                    self.show_until = now + LINGER          # linger after she finishes
                elif val not in ("idle", "asleep"):
                    self.show_until = now + 3600
                self.state = val
                self.tray_update(val)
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
        self._draw_orb(now)
        self.root.after(33, self.tick)

    def _draw_orb(self, t):
        c = self.canvas
        c.delete("all")
        colour = COLOURS.get(self.state, "#3ea6ff")
        cx, cy, r = W // 2, 60, 30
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


def make_tray(on_sleep_toggle, on_quit):
    import pystray
    from PIL import Image, ImageDraw

    def icon_img(colour):
        img = Image.new("RGBA", (64, 64), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.ellipse((6, 6, 58, 58), fill=colour)
        d.ellipse((18, 14, 34, 28), fill="#ffffffaa")
        return img

    menu = pystray.Menu(
        pystray.MenuItem("Sleep / Wake", lambda: on_sleep_toggle()),
        pystray.MenuItem("Open log", lambda: os.startfile(LOG)),
        pystray.MenuItem("Quit Iris", lambda: on_quit()),
    )
    icon = pystray.Icon("Iris", icon_img(COLOURS["loading"]), "Iris", menu)
    icon.run_detached()
    last = {"s": None}

    def update(state):
        if state != last["s"]:
            last["s"] = state
            icon.icon = icon_img(COLOURS.get(state, "#3ea6ff"))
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

    from voice.loop import VoiceLoop
    ui = OverlayUI()
    loop = VoiceLoop(ui)

    def quit_all():
        log("quit from tray")
        shutdown()

    def toggle_sleep():
        if hasattr(loop, "speaker"):
            loop.set_asleep(not loop.asleep, announce=False)

    icon, tray_update = make_tray(toggle_sleep, quit_all)

    def voice_thread():
        try:
            loop.setup()
            loop.run()
        except Exception:
            log(traceback.format_exc())
            ui.state("error")
            ui.heard("Something went wrong - right-click the tray icon > Open log")
            time.sleep(8)
        shutdown()

    threading.Thread(target=voice_thread, daemon=True).start()
    Overlay(ui, tray_update).root.mainloop()


if __name__ == "__main__":
    main()
