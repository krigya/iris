"""A global hotkey (Windows RegisterHotKey, no extra packages). It listens on its own thread and just calls back."""
import ctypes
import sys
import threading

import config

MODS = {"alt": 1, "ctrl": 2, "control": 2, "shift": 4, "win": 8}
KEYS = {"space": 0x20, "tab": 0x09, **{f"f{i}": 0x6F + i for i in range(1, 13)}}


def parse(combo: str) -> tuple[int, int] | None:
    """'ctrl+alt+i' -> (modifiers, key code). None if it isn't a usable hotkey."""
    *mods, key = combo.lower().replace(" ", "").split("+")
    code = KEYS.get(key) or (ord(key.upper()) if len(key) == 1 and key.isalnum() and key.isascii() else None)
    if not mods or not code or any(m not in MODS for m in mods):
        return None
    return sum({MODS[m] for m in mods}), code


def listen(combo: str, callback):
    if sys.platform != "win32" or not combo.strip():
        return
    parsed = parse(combo)
    if not parsed:
        config.log(f"[hotkey] can't use {combo!r}; expected something like ctrl+alt+i")
        return

    def run():
        from ctypes import wintypes
        u = ctypes.windll.user32
        if not u.RegisterHotKey(None, 1, parsed[0] | 0x4000, parsed[1]):       # 0x4000 = no repeat when held
            config.log(f"[hotkey] {combo} is already used by another program")
            return
        msg = wintypes.MSG()
        while u.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
            if msg.message == 0x0312:                    # WM_HOTKEY
                callback()
    threading.Thread(target=run, daemon=True, name="iris-hotkey").start()
