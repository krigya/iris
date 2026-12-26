"""Which window he's working in. When Iris's own chat window is in front, that's the one he came from,
so "type this into my essay" goes to the essay and never into the chat box."""
import ctypes
import os
import sys
import time

WIN = sys.platform == "win32"
_last = 0                         # the last window in front that wasn't Iris


def _u():
    return ctypes.windll.user32


def _front() -> int:
    return (_u().GetForegroundWindow() or 0) if WIN else 0


def _pid(hwnd: int) -> int:
    pid = ctypes.c_uint32()
    _u().GetWindowThreadProcessId(ctypes.c_void_p(hwnd), ctypes.byref(pid))
    return pid.value


def ours(hwnd: int) -> bool:
    return bool(hwnd) and _pid(hwnd) == os.getpid()


def track():
    """Called often by the UI: remember the last window that isn't Iris."""
    global _last
    h = _front()
    if h and not ours(h):
        _last = h


def target() -> int:
    """The window he means by "here"."""
    h = _front()
    if h and not ours(h):
        return h
    return _last if _last and WIN and _u().IsWindow(ctypes.c_void_p(_last)) else 0


def activate(hwnd: int | None = None) -> bool:
    """Put his window in front before pressing keys. False if it isn't there, so nothing gets pressed."""
    if not WIN:
        return True
    hwnd = target() if hwnd is None else hwnd
    if not hwnd or ours(hwnd) or not _u().IsWindow(ctypes.c_void_p(hwnd)):
        return False
    if _front() != hwnd:
        _u().SetForegroundWindow(ctypes.c_void_p(hwnd))
        for _ in range(20):
            time.sleep(0.02)
            if _front() == hwnd:
                time.sleep(0.05)
                break
    return _front() == hwnd


def full_screen() -> bool:
    """Is a game or video covering the whole monitor?"""
    if not WIN:
        return False
    from ctypes import wintypes
    h = _front()
    if not h or ours(h):
        return False
    name = ctypes.create_unicode_buffer(64)
    _u().GetClassNameW(ctypes.c_void_p(h), name, 64)
    if name.value in ("Progman", "WorkerW", "Shell_TrayWnd"):       # the desktop itself
        return False

    class MONITORINFO(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("mon", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
    r, mi = wintypes.RECT(), MONITORINFO(size=ctypes.sizeof(MONITORINFO))
    _u().GetWindowRect(ctypes.c_void_p(h), ctypes.byref(r))
    _u().MonitorFromWindow.restype = ctypes.c_void_p
    mon = _u().MonitorFromWindow(ctypes.c_void_p(h), 2)
    if not _u().GetMonitorInfoW(ctypes.c_void_p(mon), ctypes.byref(mi)):
        return False
    m = mi.mon
    return r.left <= m.left and r.top <= m.top and r.right >= m.right and r.bottom >= m.bottom
