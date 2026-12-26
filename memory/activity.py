"""Activity tracker: every 15 s, note which app/window Agastya is using. Stored locally in memory/activity.db.
Private-browsing windows and apps listed in IRIS_ACTIVITY_IGNORE are recorded without their titles."""
import ctypes
import os
import re
import sqlite3
import sys
import threading
import time
from collections import defaultdict
from datetime import datetime, timedelta

import config

DB_PATH = config.MEMORY_DIR / "activity.db"
INTERVAL = 15                     # seconds between samples
CHAT_TITLE = "Iris chat"          # her own window
IDLE_AFTER = 300                  # no keyboard/mouse for 5 min = idle
IGNORE_APPS = {a.strip().lower() for a in os.getenv("IRIS_ACTIVITY_IGNORE", "").split(",") if a.strip()}
PRIVATE = re.compile(r"InPrivate|Incognito|Private Browsing", re.IGNORECASE)

FRIENDLY = {
    "chrome": "Chrome", "msedge": "Edge", "code": "VS Code", "discord": "Discord", "spotify": "Spotify",
    "windowsterminal": "Terminal", "powershell": "PowerShell", "explorer": "File Explorer",
    "valorant-win64-shipping": "Valorant", "rocketleague": "Rocket League", "overwatch": "Overwatch 2",
    "osu!": "osu!", "steam": "Steam", "winword": "Word", "excel": "Excel", "powerpnt": "PowerPoint",
    "notepad": "Notepad", "obsidian": "Obsidian", "claude": "Claude", "whatsapp": "WhatsApp",
    "javaw": "Minecraft", "fortniteclient-win64-shipping": "Fortnite",
}
_TITLE_SUFFIX = re.compile(r"\s+[-–—]\s+(Google Chrome|Microsoft​? Edge|Visual Studio Code|Notepad|Word|Excel|PowerPoint)$")


# The desktop, taskbar, tray and Alt+Tab all belong to explorer.exe, but they aren't File Explorer.
_SHELL_TITLES = {"", "program manager", "task switching", "task view", "system tray overflow window.", "start", "search"}


def is_shell(app: str, title: str) -> bool:
    return app == "File Explorer" and title.strip().lower() in _SHELL_TITLES


def _connect():
    con = sqlite3.connect(DB_PATH, timeout=30)
    con.execute("CREATE TABLE IF NOT EXISTS sessions (start REAL, end REAL, app TEXT, title TEXT)")
    con.execute("CREATE INDEX IF NOT EXISTS idx_end ON sessions(end)")
    return con


# ---------- sampling (Windows) ----------
def _idle_seconds() -> float:
    class LASTINPUTINFO(ctypes.Structure):
        _fields_ = [("cbSize", ctypes.c_uint), ("dwTime", ctypes.c_uint)]
    lii = LASTINPUTINFO(ctypes.sizeof(LASTINPUTINFO), 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(lii))
    return (ctypes.windll.kernel32.GetTickCount() - lii.dwTime) / 1000


def _foreground(hwnd: int | None = None):
    """(app_name, window_title) of a window, by default the one in front."""
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    hwnd = ctypes.c_void_p(hwnd or user32.GetForegroundWindow())
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    exe = ""
    h = kernel32.OpenProcess(0x1000, False, pid.value)          # PROCESS_QUERY_LIMITED_INFORMATION
    if h:
        path = ctypes.create_unicode_buffer(512)
        size = wintypes.DWORD(512)
        if kernel32.QueryFullProcessImageNameW(h, 0, path, ctypes.byref(size)):
            exe = os.path.splitext(os.path.basename(path.value))[0]
        kernel32.CloseHandle(h)
    return FRIENDLY.get(exe.lower(), exe or "Unknown"), buf.value


def clean_title(app: str, title: str) -> str:
    if app.lower() in IGNORE_APPS or PRIVATE.search(title):
        return "[private]"
    return _TITLE_SUFFIX.sub("", title).strip()[:200]


def record(app: str, title: str, now: float | None = None):
    """Extend the current session if nothing changed, else start a new one."""
    now = now or time.time()
    con = _connect()
    last = con.execute("SELECT rowid, end, app, title FROM sessions ORDER BY rowid DESC LIMIT 1").fetchone()
    if last and last[2] == app and last[3] == title and now - last[1] < INTERVAL * 4:
        con.execute("UPDATE sessions SET end = ? WHERE rowid = ?", (now, last[0]))
    else:
        con.execute("INSERT INTO sessions VALUES (?,?,?,?)", (now, now, app, title))
    con.commit()
    con.close()


_LOCK_PORT = 47821       # only one tracker records at a time (the standalone one or Iris)
_lock_sock = None


def _try_lock() -> bool:
    global _lock_sock
    import socket
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        s.bind(("127.0.0.1", _LOCK_PORT))
        s.listen(1)
        _lock_sock = s
        return True
    except OSError:
        s.close()
        return False


def run_forever(log=print):
    """Wait until no other tracker is running, then record every INTERVAL seconds, forever."""
    while not _try_lock():
        time.sleep(60)
    log("[activity] tracking")
    while True:
        try:
            if _idle_seconds() > IDLE_AFTER:
                record("idle", "")
            else:
                app, title = _foreground()
                if title != CHAT_TITLE and not is_shell(app, title):     # neither is something he's working on
                    record(app, clean_title(app, title))
        except Exception as e:
            log(f"[activity] error: {e}")
        time.sleep(INTERVAL)


def start_tracker():
    """Inside Iris: track in the background unless the standalone tracker already is."""
    if sys.platform != "win32":
        return
    threading.Thread(target=run_forever, kwargs={"log": lambda *_: None}, daemon=True).start()


def current() -> str:
    """What he's doing right now, e.g. 'Chrome: PHAS0004_2024_PST4.pdf (12 min)'. Empty if he's just at the desktop."""
    app = title = None
    if sys.platform == "win32":
        from tools import window
        hwnd = window.target()                             # the live window; the log can be 15 s behind
        if not hwnd:
            return ""
        app, title = _foreground(hwnd)
        if is_shell(app, title):
            return ""
        title = clean_title(app, title)
    try:
        con = _connect()
        row = con.execute("SELECT start, end, app, title FROM sessions ORDER BY rowid DESC LIMIT 1").fetchone()
        con.close()
    except Exception:
        row = None
    if app is not None and (not row or (row[2], row[3]) != (app, title) or time.time() - row[1] > INTERVAL * 4):
        return app + (f": {title}" if title else "")
    if not row or time.time() - row[1] > INTERVAL * 4 or is_shell(row[2], row[3]):
        return ""
    mins = int((row[1] - row[0]) / 60)
    return f"{row[2]}" + (f": {row[3]}" if row[3] else "") + (f" ({mins} min)" if mins else "")


# ---------- reading it back ----------
def _fmt(secs: float) -> str:
    m = int(round(secs / 60))
    return f"{m // 60}h {m % 60:02d}m" if m >= 60 else f"{m}m"


def minutes(start: datetime, end: datetime) -> float:
    """How long he was actually using the PC."""
    s, e = start.timestamp(), end.timestamp()
    con = _connect()
    rows = con.execute("SELECT start, end, app, title FROM sessions WHERE end >= ? AND start <= ?", (s, e)).fetchall()
    con.close()
    return sum(max(0, min(b, e) - max(a, s)) for a, b, app, title in rows if app != "idle" and not is_shell(app, title)) / 60


def summary(start: datetime, end: datetime, max_lines: int = 25) -> str:
    s, e = start.timestamp(), end.timestamp()
    con = _connect()
    rows = con.execute("SELECT start, end, app, title FROM sessions WHERE end >= ? AND start <= ? ORDER BY start",
                       (s, e)).fetchall()
    con.close()
    header = f"Activity {start:%a %d %b %H:%M} to {end:%H:%M}"
    if not rows:
        return header + ": nothing recorded (PC off, or Iris wasn't running)."

    by_app, blocks = defaultdict(float), []
    for a, b, app, title in rows:
        a, b = max(a, s), min(b + INTERVAL, e)
        if b <= a or is_shell(app, title):
            continue
        by_app[app] += b - a
        if blocks and blocks[-1]["app"] == app and a - blocks[-1]["end"] < 120:
            blk = blocks[-1]
            blk["end"] = b
        else:
            blk = {"app": app, "start": a, "end": b, "titles": defaultdict(float)}
            blocks.append(blk)
        if title:
            blk["titles"][title] += b - a

    totals = ", ".join(f"{app} {_fmt(t)}" for app, t in sorted(by_app.items(), key=lambda x: -x[1]) if t >= 60)
    lines = [f"{header}", f"Time by app: {totals or 'under a minute of activity'}", "Timeline:"]
    for blk in [b for b in blocks if b["end"] - b["start"] >= 180][:max_lines]:
        top = sorted(blk["titles"].items(), key=lambda x: -x[1])[:2]
        what = "; ".join(t for t, _ in top)
        lines.append(f"- {datetime.fromtimestamp(blk['start']):%H:%M}-{datetime.fromtimestamp(blk['end']):%H:%M} "
                     f"{blk['app']} ({_fmt(blk['end'] - blk['start'])})" + (f": {what}" if what else ""))
    return "\n".join(lines)


def day_range(day: str = "today", from_hour: float | None = None, to_hour: float | None = None):
    now = datetime.now()
    d = day.strip().lower()
    if d in ("", "today"):
        base = now
    elif d == "yesterday":
        base = now - timedelta(days=1)
    else:
        base = datetime.strptime(d, "%Y-%m-%d")
    midnight = base.replace(hour=0, minute=0, second=0, microsecond=0)
    start = midnight + timedelta(hours=from_hour or 0)
    end = midnight + timedelta(hours=to_hour if to_hour is not None else 24)
    return start, min(end, now)
