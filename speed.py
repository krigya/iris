"""Windows slows down programs whose window isn't in front, and Iris never has one in front. Measured 26 Dec 2026:
one short sentence of her voice took 2.25 s slowed down and 0.24 s at full speed. She only works for a moment at a
time, so asking for full speed costs next to nothing when she's idle."""
import ctypes
import sys


def full_speed() -> bool:
    if sys.platform != "win32":
        return False
    from ctypes import wintypes as w

    class State(ctypes.Structure):
        _fields_ = [("version", w.ULONG), ("control", w.ULONG), ("state", w.ULONG)]
    k = ctypes.WinDLL("kernel32", use_last_error=True)
    k.GetCurrentProcess.restype = w.HANDLE
    k.SetProcessInformation.argtypes = [w.HANDLE, ctypes.c_int, ctypes.c_void_p, w.DWORD]
    s = State(1, 1, 0)                         # execution speed: decided by me, and not throttled
    return bool(k.SetProcessInformation(k.GetCurrentProcess(), 4, ctypes.byref(s), ctypes.sizeof(s)))
