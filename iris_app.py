"""Iris without the terminal: a tray icon + a floating orb with live subtitles.
Run hidden with:  .venv\\Scripts\\pythonw.exe iris_app.py   (or the 'Iris' shortcut from install_iris.py)"""
import ctypes
import json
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
import levels
from tools import screen, window  # noqa: F401  (screen sets DPI awareness before any window is created)

RESTING = ("idle", "asleep", "no mic")
LOG = config.MEMORY_DIR / "iris.log"
KEY = "#010203"                      # this colour becomes see-through (subtitles)
W, H, ORB = 820, 110, 120            # subtitles, and the orb's own window (at 100% scaling)
LINGER = 4.0                         # seconds the subtitles stay after she finishes
ICON = config.ROOT / "assets" / "iris.ico"


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")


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

    def problem(self, text):
        self.q.put(("problem", text))

    def quit(self):
        self.q.put(("quit", None))

    def code(self, block):
        self.q.put(("code", block))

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
        from orb import OrbModel, animations_on
        self.tk, self.ui, self.tray_update = tk, ui, tray_update
        self.root = root = tk.Tk()
        if sys.platform == "win32" and ICON.exists():
            root.iconbitmap(default=str(ICON))               # title bar and taskbar, for every window
        root.overrideredirect(True)
        root.attributes("-topmost", True)
        root.config(bg=KEY)
        root.attributes("-transparentcolor", KEY)

        # Two windows: the subtitles let clicks through, the orb doesn't (its see-through parts still do).
        self.orb = orb = tk.Toplevel(root, cursor="hand2")
        orb.overrideredirect(True)
        orb.attributes("-topmost", True)
        orb.bind("<Button-1>", self._press)
        orb.bind("<B1-Motion>", self._drag)
        orb.bind("<ButtonRelease-1>", self._release)
        orb.bind("<Enter>", lambda e: setattr(self, "hover", True))
        orb.bind("<Leave>", lambda e: setattr(self, "hover", False))
        self.model, self.animations_on = OrbModel(animations_on()), animations_on
        self.layer = None
        self.chat = ChatWindow(root, session)
        from brain.gpu import Keeper
        self.session = session
        self.gpu = Keeper(load=lambda: session.brain.warm_up(voice=True))

        self.scale = root.winfo_fpixels("1i") / 96
        self.you_lbl = tk.Label(root, text="", fg="#aab0bb", bg=KEY, font=("Segoe UI", 11, "italic"), justify="center")
        self.you_lbl.pack()
        self.reply_lbl = tk.Label(root, text="", fg="white", bg=KEY, font=("Segoe UI", 13), justify="center")
        self.reply_lbl.pack(pady=(4, 0))
        for lbl in (self.you_lbl, self.reply_lbl):
            lbl.config(wraplength=round((W - 60) * self.scale))

        self.state, self.you, self.reply = "loading", "", ""
        self.show_until, self.shown = time.time() + 3600, True
        self.typed, self.hidden, self.orb_shown, self.running = False, False, True, True
        self.problem, self.hover, self.press, self.moved = None, False, None, False
        self.last = self.checked = self.drawn = 0.0
        self.tray_state = None
        self._place_orb()
        self._click_through(root, 0x20)
        window.own("subtitles", int(root.wm_frame(), 16))
        self.job = root.after(16, self.tick)

    # ---------- where things are ----------
    def _place_orb(self):
        """Where he left it, or bottom centre if that's new or its monitor has gone."""
        from chat_window import load_settings, on_a_monitor
        sw, sh = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        size = round(ORB * self.scale)
        x, y = load_settings().get("orb") or (None, None)
        if x is None or not on_a_monitor(x, y + size // 2, size):
            x, y = (sw - size) // 2, sh - round((ORB + H + 60) * self.scale)
        self.orb.geometry(f"{size}x{size}+{x}+{y}")
        self.pos = (x, y)
        self._fit(size)
        self._place_subtitles()

    def _fit(self, size):
        """(Re)make the orb's picture for this size, so it's sharp at any scaling."""
        from orb import LayeredWindow
        if self.layer and self.layer.size == size:
            return
        if self.layer:
            self.layer.close()
        self.orb.update_idletasks()
        hwnd = int(self.orb.wm_frame(), 16)
        self.layer = LayeredWindow(hwnd, size)
        window.own("orb", hwnd)

    def _place_subtitles(self):
        """Under the orb, or above it when there's no room below."""
        w, h, size = round(W * self.scale), round(H * self.scale), self.layer.size
        x, y = self.pos
        bottom = window.monitor_bottom(x + size // 2, y + size // 2) or self.root.winfo_screenheight()
        top = y + size if y + size + h <= bottom else y - h
        self.root.geometry(f"{w}x{h}+{x + size // 2 - w // 2}+{top}")

    def _press(self, e):
        self.press, self.moved = (e.x_root, e.y_root, *self.pos), False

    def _drag(self, e):
        if not self.press:
            return
        dx, dy = e.x_root - self.press[0], e.y_root - self.press[1]
        if self.moved or abs(dx) + abs(dy) > 6 * self.scale:         # a shaky click isn't a drag
            self.moved = True
            self.pos = (self.press[2] + dx, self.press[3] + dy)
            self.orb.geometry(f"+{self.pos[0]}+{self.pos[1]}")
            self._place_subtitles()

    def _release(self, e):
        from chat_window import save_settings
        if self.moved:
            save_settings(orb=list(self.pos))
        elif self.press:
            self.chat.show()
        self.press = None

    @staticmethod
    def _click_through(win, transparent):
        """Never takes focus and is hidden from alt-tab. transparent=0x20: clicks pass through it too."""
        if sys.platform != "win32":
            return
        win.update_idletasks()
        hwnd = int(win.wm_frame(), 16)
        u = ctypes.windll.user32
        style = u.GetWindowLongW(hwnd, -20)
        u.SetWindowLongW(hwnd, -20, style | 0x80000 | transparent | 0x80 | 0x08000000)

    def _set_label(self, lbl, text):
        if text != getattr(lbl, "now", None):
            lbl.now = text
            lbl.config(text=text, bg="#14161c" if text else KEY, padx=12 if text else 0, pady=4 if text else 0)

    # ---------- every frame ----------
    def tick(self):
        t = time.perf_counter()
        try:
            self._tick()
        except Exception:
            log(traceback.format_exc())                 # one bad frame mustn't freeze the orb and the chat
        if self.running:
            wait = (16 if self.orb_shown and self.model.fps > 30 else 33) - (time.perf_counter() - t) * 1000
            self.job = self.root.after(max(1, round(wait)), self.tick)

    def stop(self):
        """Quitting: everything disappears at once, even while the models are still being unloaded."""
        self.running = False
        self.chat.hide()
        self.root.withdraw()
        self.orb.withdraw()
        if self.layer:
            self.layer.close()
            self.layer = None

    def orb_state(self) -> str:
        """What the orb shows. A question or a problem only takes over when she isn't busy."""
        if self.state in ("thinking", "speaking", "loading", "asleep"):
            return self.state
        if self.chat.question:
            return "confirm"
        return "error" if self.problem and self.state != "listening" else self.state

    def _tick(self):
        now = time.time()
        window.track()
        while self.running and not self.ui.q.empty():
            self._event(*self.ui.q.get(), now)
        if not self.running:
            return

        state = self.orb_state()
        if state != self.tray_state:
            self.tray_state = state
            self.tray_update(state)
        visible = now < self.show_until
        if visible != self.shown:
            self.root.attributes("-alpha", 0.96 if visible else 0.0)
            self.shown = visible
            if not visible:
                self.you = self.reply = ""
        self._set_label(self.you_lbl, self.you)
        text = " ".join(self.reply.split())
        self._set_label(self.reply_lbl, ("…" + text[-260:]) if len(text) > 260 else text)

        if now - self.checked > .5:                         # twice a second is plenty for these
            self.checked = now
            self._look_around()
        self._draw(state)
        self.chat.tick()

    def _look_around(self):
        from chat_window import on_a_monitor
        self.hidden = window.full_screen()
        self.chat.stay_on_top(not self.hidden)
        if self.session.ready.is_set():
            self.gpu.tick(self.hidden, busy=self.session.current is not None)
        self.model.motion = self.animations_on()
        show = not (self.hidden and config.ORB_IN_GAMES != "still")
        if show != self.orb_shown:
            self.orb_shown = show
            if sys.platform == "win32":                     # Tk's own way of showing it could take focus
                ctypes.windll.user32.ShowWindow(ctypes.c_void_p(int(self.orb.wm_frame(), 16)), 4 if show else 0)
        size = self.layer.size
        if not self.press and not on_a_monitor(self.pos[0], self.pos[1] + size // 2, size):
            self._place_orb()
        scale = window.scale_of(int(self.orb.wm_frame(), 16)) or self.scale
        if scale != self.scale and not self.press:
            self.scale = scale
            self.orb.geometry(f"{round(ORB * scale)}x{round(ORB * scale)}")
            self._fit(round(ORB * scale))
            self._place_subtitles()

    def _draw(self, state):
        if not self.orb_shown:
            return
        self.model.set_state(state)
        t = time.perf_counter()
        still = self.hidden                                 # over a game with IRIS_ORB_IN_GAMES=still
        if t - self.drawn < (.5 if still else .9 / self.model.fps):
            return
        self.model.step(min(t - self.drawn, .1), 0 if still else levels.current(state))
        self.drawn = t
        self.layer.show(self.model.frame(self.layer.size))
        self._tell_problem()

    def _tell_problem(self):
        """Hovering over the orb while something's wrong says what, in the subtitles."""
        why = self.problem if self.hover else None
        if why and self.problem and not self.reply:
            self.reply, self.show_until, self.telling = why, time.time() + 3600, True
        elif not why and getattr(self, "telling", False):
            self.reply, self.show_until, self.telling = "", 0, False

    def _event(self, kind, val, now):
        if kind == "quit":
            return self.stop()
        if kind == "open_chat":
            return self.chat.show()
        if kind == "problem":
            self.problem = val
            return
        if kind == "heard":
            val, self.typed = val
        elif kind == "reply_start":
            self.typed = val
        self.chat.handle(kind, val)
        if kind == "state":
            if val in RESTING and self.state not in RESTING:
                self.show_until = now + LINGER              # subtitles linger after she finishes
            elif val not in RESTING:
                self.show_until = now + 3600
            self.state = val
        elif kind in ("notice", "code"):
            if not window.full_screen() and not self.chat.visible:
                self.chat.show(focus=False)
        elif self.typed:
            pass                                            # typed chat stays in the chat window
        elif kind == "heard":
            self.you, self.reply = f"“{val}”", ""
        elif kind == "reply_start":
            self.reply = ""
        elif kind == "piece":
            self.reply += val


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


RESTARTS = config.MEMORY_DIR / "restarts.json"


def may_restart(now: float | None = None) -> bool:
    """At most 3 restarts in 10 minutes, so a fault she can't get past doesn't loop for ever."""
    now = now or time.time()
    try:
        recent = [t for t in json.loads(RESTARTS.read_text()) if now - t < 600]
    except (OSError, ValueError, TypeError):
        recent = []
    if len(recent) >= 3:
        return False
    RESTARTS.write_text(json.dumps(recent + [now]))
    return True


def restart():
    log("[crash] starting again")
    subprocess.Popen([sys.executable, str(config.ROOT / "iris_app.py"), "--restarted"], cwd=config.ROOT)
    os._exit(1)


def only_one(restarted: bool) -> socket.socket | None:
    """The lock that stops a second Iris. After a crash, give the old one a moment to let go of it."""
    for _ in range(20 if restarted else 1):
        lock = socket.socket()
        try:
            lock.bind(("127.0.0.1", 47822))
            return lock
        except OSError:
            lock.close()
            time.sleep(.5 if restarted else 0)
    return None


def main():
    lock = only_one("--restarted" in sys.argv)
    if not lock:
        return

    if sys.platform == "win32":                              # or the taskbar groups her with Python, with its icon
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Iris.Assistant")

    from voice.loop import VoiceLoop
    ui = OverlayUI()
    loop = VoiceLoop(ui)

    def quit_all():
        log("quit")
        ui.quit()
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
            if may_restart():
                ui.problem("Something went wrong. Starting again.")
                time.sleep(2)
                restart()
            ui.state("idle")
            ui.problem("Something went wrong. Right-click the tray icon and choose Open log.")
            ui.notice("Something went wrong, so I have to close. Right-click the tray icon and choose Open log.")
            time.sleep(8)
        shutdown()

    threading.Thread(target=voice_thread, daemon=True).start()
    Overlay(ui, tray_update, loop.session).root.mainloop()


if __name__ == "__main__":
    main()
