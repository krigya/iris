"""Which window he's working in. When Iris's own chat window is in front, that's the one he came from,
so "type this into my essay" goes to the essay and never into the chat box."""
import ctypes
import os
import sys
import time
from contextlib import contextmanager

WIN = sys.platform == "win32"
_own: dict[str, int] = {}         # Iris's own windows, kept out of her screenshots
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


# Parts of Windows itself. Clicking her tray icon puts one of these in front, but it's never what he means by "here".
SHELL = {"Progman", "WorkerW", "Shell_TrayWnd", "Shell_SecondaryTrayWnd", "NotifyIconOverflowWindow",
         "TopLevelWindowForOverflowXamlIsland", "XamlExplorerHostIslandWindow", "MultitaskingViewFrame"}


def _class(hwnd: int) -> str:
    name = ctypes.create_unicode_buffer(64)
    _u().GetClassNameW(ctypes.c_void_p(hwnd), name, 64)
    return name.value


def his(hwnd: int) -> bool:
    """A real app window: not Iris, not the taskbar, tray or desktop."""
    return bool(hwnd) and not ours(hwnd) and _class(hwnd) not in SHELL


def usable(hwnd: int) -> bool:
    """Still open, and not minimised or closed to the background."""
    return bool(hwnd) and bool(_u().IsWindow(ctypes.c_void_p(hwnd))) and bool(_u().IsWindowVisible(ctypes.c_void_p(hwnd))) \
        and not _u().IsIconic(ctypes.c_void_p(hwnd))


def track():
    """Called often by the UI: remember the last app window he used."""
    global _last
    h = _front()
    if his(h):
        _last = h


def target() -> int:
    """The window he means by "here"."""
    if not WIN:
        return 0
    h = _front()
    if his(h):
        return h
    return _last if usable(_last) else 0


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


def monitor_bottom(x: int, y: int) -> int | None:
    """Where the usable part of that monitor ends (above the taskbar)."""
    if not WIN:
        return None
    from ctypes import wintypes

    class INFO(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("mon", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
    u = ctypes.WinDLL("user32")
    u.MonitorFromPoint.argtypes, u.MonitorFromPoint.restype = [wintypes.POINT, wintypes.DWORD], ctypes.c_void_p
    u.GetMonitorInfoW.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
    info = INFO(size=ctypes.sizeof(INFO))
    return info.work.bottom if u.GetMonitorInfoW(u.MonitorFromPoint(wintypes.POINT(x, y), 2), ctypes.byref(info)) else None


def scale_of(hwnd: int) -> float:
    """The scaling of the monitor it's on: 1.0, 1.5, 2.0..."""
    return (_u().GetDpiForWindow(ctypes.c_void_p(hwnd)) or 96) / 96 if WIN else 1.0


def own(name: str, hwnd: int):
    _own[name] = hwnd


@contextmanager
def out_of_shot():
    """Her windows are invisible to screenshots taken inside this, so a pinned chat doesn't hide what he's asking
    about. He still sees them, and his own screenshots and screen shares aren't affected afterwards."""
    done = []
    try:
        if WIN:
            for h in _own.values():
                if _u().SetWindowDisplayAffinity(ctypes.c_void_p(h), 0x11):      # WDA_EXCLUDEFROMCAPTURE
                    done.append(h)
            if done:
                time.sleep(0.06)                          # let Windows redraw once
        yield
    finally:
        for h in done:
            _u().SetWindowDisplayAffinity(ctypes.c_void_p(h), 0)


def full_screen() -> bool:
    """Is a game or video covering the whole monitor?"""
    if not WIN:
        return False
    from ctypes import wintypes
    h = _front()
    if not h or ours(h):
        return False
    if _class(h) in SHELL:                                 # the desktop itself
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
