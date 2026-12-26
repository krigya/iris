"""Iris's hands: type at the cursor, insert LaTeX, press shortcuts, simple voice game controls.
Safety: only acts when asked; Enter-type keys need confirmation; refuses game input in anti-cheat games."""
import ctypes
import os
import sys
import threading
import time

from . import confirm, tool, window

# ---------------------------------------------------------------- low-level input (Windows SendInput)
_LONG, _DWORD, _WORD, _PTR = ctypes.c_long, ctypes.c_uint32, ctypes.c_uint16, ctypes.c_size_t
_user32 = ctypes.WinDLL("user32", use_last_error=True) if sys.platform == "win32" else None


class _MOUSE(ctypes.Structure):
    _fields_ = [("dx", _LONG), ("dy", _LONG), ("mouseData", _DWORD),
                ("dwFlags", _DWORD), ("time", _DWORD), ("dwExtraInfo", _PTR)]


class _KEYB(ctypes.Structure):
    _fields_ = [("wVk", _WORD), ("wScan", _WORD), ("dwFlags", _DWORD), ("time", _DWORD), ("dwExtraInfo", _PTR)]


class _HW(ctypes.Structure):
    _fields_ = [("uMsg", _DWORD), ("wParamL", _WORD), ("wParamH", _WORD)]


class _U(ctypes.Union):
    _fields_ = [("ki", _KEYB), ("mi", _MOUSE), ("hi", _HW)]


class _INPUT(ctypes.Structure):
    _fields_ = [("type", _DWORD), ("u", _U)]


def _send(*inputs):
    arr = (_INPUT * len(inputs))(*inputs)
    _user32.SendInput(len(inputs), arr, ctypes.sizeof(_INPUT))


def _vk(vk, up=False):
    return _INPUT(type=1, u=_U(ki=_KEYB(wVk=vk, wScan=0, dwFlags=2 if up else 0, time=0, dwExtraInfo=0)))


def _sc(scan, up=False):
    """Hardware scancode - what games listen to."""
    return _INPUT(type=1, u=_U(ki=_KEYB(wVk=0, wScan=scan, dwFlags=0x8 | (2 if up else 0), time=0, dwExtraInfo=0)))


def _mouse_move(dx, dy):
    _send(_INPUT(type=0, u=_U(mi=_MOUSE(dx=dx, dy=dy, mouseData=0, dwFlags=0x1, time=0, dwExtraInfo=0))))


VK = {"ctrl": 0x11, "control": 0x11, "shift": 0x10, "alt": 0x12, "win": 0x5B, "windows": 0x5B,
      "enter": 0x0D, "return": 0x0D, "tab": 0x09, "esc": 0x1B, "escape": 0x1B, "backspace": 0x08,
      "delete": 0x2E, "del": 0x2E, "home": 0x24, "end": 0x23, "pageup": 0x21, "pagedown": 0x22,
      "left": 0x25, "up": 0x26, "right": 0x27, "down": 0x28, "space": 0x20,
      **{f"f{i}": 0x6F + i for i in range(1, 13)}}


def _key_code(name: str) -> int:
    name = name.strip().lower()
    if name in VK:
        return VK[name]
    if len(name) == 1 and name.isalnum():
        return ord(name.upper())
    raise ValueError(f"unknown key '{name}'")


def hotkey(combo: str):
    codes = [_key_code(k) for k in combo.replace(" ", "").split("+")]
    _send(*[_vk(c) for c in codes])
    time.sleep(0.03)
    _send(*[_vk(c, up=True) for c in reversed(codes)])


# ---------------------------------------------------------------- clipboard (paste = fast + handles any symbols)
def _get_clip():
    import win32clipboard as cb
    cb.OpenClipboard()
    try:
        return cb.GetClipboardData(cb.CF_UNICODETEXT) if cb.IsClipboardFormatAvailable(cb.CF_UNICODETEXT) else None
    finally:
        cb.CloseClipboard()


def _set_clip(text):
    import win32clipboard as cb
    cb.OpenClipboard()
    try:
        cb.EmptyClipboard()
        cb.SetClipboardText(text, cb.CF_UNICODETEXT)
    finally:
        cb.CloseClipboard()


def _where() -> tuple[str, str]:
    from memory.activity import _foreground, clean_title
    app, title = _foreground(window.target() or None)      # never Iris's own chat window
    return app, clean_title(app, title)


def paste_text(text: str) -> str:
    app, title = _where()
    if app in ("Terminal", "PowerShell"):
        return "Didn't type: the active window is the terminal. Click into the place you want the text first."
    if app.lower() in BLOCKED_GAMES:
        return f"Didn't type: {app} has anti-cheat and simulated input could get his account banned."
    if not window.activate():
        return "Didn't type: I can't tell which window you mean. Click where you want the text, then ask again."
    try:
        old = _get_clip()
    except Exception:
        old = None
    _set_clip(text)
    time.sleep(0.05)
    hotkey("ctrl+v")
    time.sleep(0.3)
    if old is not None:
        try:
            _set_clip(old)              # put his clipboard back
        except Exception:
            pass
    from skills.undo import can_undo
    hwnd = window.target()
    can_undo(f"I took the text back out of {app}", lambda: None if window.activate(hwnd) and not hotkey("ctrl+z") else
             f"I couldn't get back to {app}, so the text is still there.")
    return f"Typed {len(text)} characters into {app}" + (f" ({title})" if title else "") + "."


# ---------------------------------------------------------------- tools: typing
@tool(
    "type_text",
    "Type text at Agastya's cursor in the window he's using (essay, notes, code, search box). Use ONLY when he "
    "explicitly asks you to type / write / put / insert something. Type exactly the text, nothing else. "
    "Afterwards just say it's done - don't read it back.",
    {"text": {"type": "string", "description": "The exact text to type."}},
    ["text"],
)
def type_text(text: str):
    return paste_text(text)


@tool(
    "insert_latex",
    "Insert LaTeX at his cursor (Overleaf, VS Code, etc.) when he dictates maths. YOU convert his spoken words "
    "to correct LaTeX first, e.g. 'integral from zero to infinity of e to the minus x squared dx' -> "
    "'\\int_0^\\infty e^{-x^2}\\,dx'; 'h bar omega over two' -> '\\frac{\\hbar\\omega}{2}'. "
    "mode: 'none' (default, just the LaTeX), 'inline' ($...$) or 'display' (\\[...\\]). Don't read the LaTeX aloud.",
    {
        "latex": {"type": "string", "description": "The LaTeX code."},
        "mode": {"type": "string", "description": "'none', 'inline' or 'display'."},
    },
    ["latex"],
)
def insert_latex(latex: str, mode: str = "none"):
    latex = latex.strip().strip("$").strip()
    if mode == "inline":
        latex = f"${latex}$"
    elif mode == "display":
        latex = f"\\[\n{latex}\n\\]"
    return paste_text(latex) + f" LaTeX: {latex}"


CONFIRM_KEYS = ("enter", "return")


@tool(
    "press_keys",
    "Press a keyboard shortcut in his active window, e.g. 'ctrl+s', 'ctrl+z', 'ctrl+b', 'alt+tab', 'ctrl+shift+t', "
    "'backspace', 'tab'. Anything with Enter (sending/submitting) is held until he says yes.",
    {
        "keys": {"type": "string", "description": "e.g. 'ctrl+s'. Several in a row: separate with commas."},
    },
    ["keys"],
)
def press_keys(keys: str):
    combos = [k.strip().lower() for k in keys.split(",") if k.strip()]
    app, title = _where()
    hwnd = window.target()
    if any(any(c in combo for c in CONFIRM_KEYS) for combo in combos):
        return confirm.ask(f"Press {', '.join(combos)} in {app}?", lambda: _press(combos, app, hwnd))
    return _press(combos, app, hwnd)


def _press(combos: list[str], app: str, hwnd: int) -> str:
    if not window.activate(hwnd):                            # the same window he was asked about, or nothing
        return f"Didn't press anything: {app} isn't there any more."
    for combo in combos:
        hotkey(combo)
        time.sleep(0.08)
    return f"Pressed {', '.join(combos)} in {app}."


# ---------------------------------------------------------------- tools: games
BLOCKED_GAMES = {g.strip().lower() for g in os.getenv(
    "IRIS_NO_GAME_CONTROL", "Valorant,Overwatch 2,Fortnite,Rocket League,League of Legends,Apex Legends,"
    "Counter-Strike 2,cs2,Call of Duty,Riot Client").split(",")}
SC = {"w": 0x11, "a": 0x1E, "s": 0x1F, "d": 0x20, "space": 0x39, "shift": 0x2A, "ctrl": 0x1D, "e": 0x12,
      "q": 0x10, "r": 0x13, "f": 0x21, "tab": 0x0F, "esc": 0x01, "1": 0x02, "2": 0x03, "3": 0x04, "4": 0x05}
ACTIONS = {
    "forward": ["w"], "back": ["s"], "left": ["a"], "right": ["d"], "sprint": ["shift", "w"],
    "jump": ["space"], "crouch": ["ctrl"], "interact": ["e"], "reload": ["r"],
    "slot1": ["1"], "slot2": ["2"], "slot3": ["3"], "slot4": ["4"],
}
TURN_PIXELS = int(os.getenv("IRIS_TURN_PIXELS", "400"))     # mouse movement for a 90 degree turn - tune per game
_stop = threading.Event()
_worker: threading.Thread | None = None


def _do_action(action: str, seconds: float):
    if action in ("turn_left", "turn_right", "turn_around"):
        total = {"turn_left": -TURN_PIXELS, "turn_right": TURN_PIXELS, "turn_around": 2 * TURN_PIXELS}[action]
        steps = 20
        for _ in range(steps):
            if _stop.is_set():
                return
            _mouse_move(total // steps, 0)
            time.sleep(0.01)
        return
    keys = [SC[k] for k in ACTIONS[action]]
    _send(*[_sc(k) for k in keys])
    end = time.time() + (0.1 if action in ("jump", "interact", "reload") or action.startswith("slot") else seconds)
    while time.time() < end and not _stop.is_set():
        time.sleep(0.02)
    _send(*[_sc(k, up=True) for k in reversed(keys)])


@tool(
    "game_action",
    "Control a casual/single-player game he's playing by voice: forward, back, left, right, sprint, jump, crouch, "
    "interact, reload, slot1-slot4, turn_left, turn_right, turn_around, or stop. Movement runs in the background "
    "so he can say 'stop' any time. Reply in 2-3 words ('Walking forward.').",
    {
        "action": {"type": "string", "description": "One of the actions listed."},
        "seconds": {"type": "number", "description": "How long to hold movement (default 2, max 8)."},
    },
    ["action"],
)
def game_action(action: str, seconds: float = 2):
    global _worker
    action = action.strip().lower().replace(" ", "_")
    _stop.set()                                          # cancel whatever was running
    if _worker and _worker.is_alive():
        _worker.join(timeout=1)
    if action == "stop":
        return "Stopped."
    app, _ = _where()
    if app.lower() in BLOCKED_GAMES:
        return f"Refused: {app} has anti-cheat and simulated input could get his account banned."
    if action not in ACTIONS and action not in ("turn_left", "turn_right", "turn_around"):
        return f"Unknown action '{action}'."
    _stop.clear()
    _worker = threading.Thread(target=_do_action, args=(action, min(max(seconds, 0.1), 8)), daemon=True)
    _worker.start()
    return f"Doing {action.replace('_', ' ')}" + (f" for {seconds:g}s" if action in ACTIONS and seconds else "") + "."


# ---------------------------------------------------------------- tools: jump to a chat inside an app
CHAT_APPS = {
    # app name -> (keys that open its chat search, keys that open the top result)
    "whatsapp": ("ctrl+f", ["down", "enter"]),
    "discord": ("ctrl+k", ["enter"]),
}


@tool(
    "open_chat",
    "Open a specific chat/group/channel inside WhatsApp or Discord (e.g. 'go to the QST group on WhatsApp', "
    "'open my DMs with Jai on Discord'). Only OPENS the chat - never sends anything.",
    {
        "app": {"type": "string", "description": "'WhatsApp' or 'Discord'."},
        "name": {"type": "string", "description": "Chat, group or person name (as much as he said)."},
    },
    ["app", "name"],
)
def open_chat(app: str, name: str):
    from .apps import open_app
    key = app.strip().lower()
    if key not in CHAT_APPS:
        return f"Can't open chats inside {app} yet - only WhatsApp and Discord."
    search_keys, open_keys = CHAT_APPS[key]
    launched = open_app(app)                       # opens it, or brings it to the front
    if not launched.startswith("Opened"):
        return launched
    for _ in range(20):                            # wait up to 4 s for it to be in front
        time.sleep(0.2)
        if _where()[0].lower().startswith(key):
            break
    else:
        return f"{app} didn't come to the front, so I didn't type anything."
    time.sleep(0.4)
    hotkey(search_keys)
    time.sleep(0.3)
    hotkey("ctrl+a")                               # clear any old search text
    paste_text(name)
    time.sleep(1.2)                                # let results appear
    for k in open_keys:                            # Enter here opens a chat - it can't send a message
        hotkey(k)
        time.sleep(0.15)
    return f"Searched {app} for '{name}' and opened the top result. If it's the wrong chat, he can say so."
