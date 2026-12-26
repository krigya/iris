"""The orb: the icon's three petals, alive. OrbModel turns a state and a sound level into a picture;
LayeredWindow shows it with real transparency (smooth edges on any wallpaper)."""
import ctypes
import sys
from math import cos, exp, pi, sin

import numpy as np

from icon import CENTRE, PETALS, arc
from palette import AMBER, GREY, WHITE, rgb

TURN = 2 * pi
SPIN_SECONDS = 1.5                # one whole turn while thinking: quick, then easing almost to a stop

#            half width, length, brightness, centre dot, grey, slash, amber ring
LOOKS = {
    "idle":      (.285, .90, .62, .00, 0, 0, 0),
    "listening": (.275, 1.0, 1.0, .13, 0, 0, 0),
    "thinking":  (.270, .92, 1.0, .00, 0, 0, 0),
    "speaking":  (.295, .88, 1.0, .00, 0, 0, 0),
    "confirm":   (.285, .74, .95, .00, 0, 0, 1),
    "asleep":    (.075, .80, .32, .00, .5, 0, 0),
    "loading":   (.110, .82, .55, .00, .7, 0, 0),
    "no mic":    (.285, .90, .70, .00, 1, 1, 0),
    "error":     (.285, .90, .75, .00, 0, 0, 0),
}
FAST = {"listening", "thinking", "speaking"}


def animations_on() -> bool:
    """Windows' Settings > Accessibility > Visual effects > Animation effects."""
    if sys.platform != "win32":
        return True
    on = ctypes.c_int(1)
    ctypes.windll.user32.SystemParametersInfoW(0x1042, 0, ctypes.byref(on), 0)
    return bool(on.value)


class OrbModel:
    def __init__(self, motion: bool = True):
        self.motion = motion
        self.state, self.since, self.t = "loading", 0.0, 0.0
        self.look = np.array(LOOKS["loading"], float)
        self.angle = self.level = self.pulse = 0.0
        self._grid = None
        self.dot = 0.0                                   # the small amber error dot

    def set_state(self, state: str):
        state = state if state in LOOKS else "idle"
        if state != self.state:
            self.state, self.since = state, self.t

    @property
    def fps(self) -> int:
        settling = self.t - self.since < .8
        return 60 if self.state in FAST or settling else 15

    def step(self, dt: float, level: float = 0.0):
        """Move on by dt seconds. level: how loud he (listening) or she (speaking) is, 0 to 1."""
        dt = min(dt, .1)
        self.t += dt
        self.look += (np.array(LOOKS[self.state]) - self.look) * (1 - exp(-dt / .08))       # settles in ~250 ms
        level = min(max(level, 0), 1) if self.state in ("listening", "speaking") else 0
        self.level += (level - self.level) * (1 - exp(-dt / (.03 if level > self.level else .11)))
        self.dot += ((self.state == "error" and self.t - self.since > .7) - self.dot) * (1 - exp(-dt / .08))
        since = self.t - self.since
        self.pulse = sin(pi * since / .7) if self.state == "error" and since < .7 else 0.0
        if self.state == "thinking" and self.motion:
            p = (since / SPIN_SECONDS) % 1
            # speed over one turn: a slow drift, a smooth rush, a slow drift. It averages exactly one turn.
            self.angle += dt * TURN / SPIN_SECONDS * (.12 + .88 * (1 - cos(TURN * p)) ** 2 / 1.5)
        else:                                            # finish the turn it's on, so the petals always land upright
            rest = np.ceil(self.angle / TURN - .02) * TURN
            self.angle += (rest - self.angle) * (1 - exp(-dt / .13))
            if abs(rest - self.angle) < .002:
                self.angle = 0.0

    def frame(self, size: int) -> np.ndarray:
        """size x size x 4, premultiplied BGRA, which is what Windows wants."""
        width, length, bright, dot, grey, slash, ring = self.look
        t, lvl, move = self.t, self.level, self.motion
        px = 2 / size
        px *= 1.28                                       # room round the edge for the soft light
        if self._grid is None or self._grid[0].shape[0] != size:
            g = ((np.arange(size) + .5) / size * 2 - 1).astype(np.float32) * 1.28
            gx, gy = np.meshgrid(g, g - .025)
            self._grid = gx, gy, np.clip((1.2 - np.hypot(gx, gy)) / .2, 0, 1)
        x, y, fade = self._grid
        f32 = np.float32
        breathe = sin(TURN * t / 5) if self.state in ("idle", "asleep") and move else 0.0
        bright = bright * (1 + .12 * sin(TURN * t / 5) * (self.state in ("idle", "asleep")))
        if self.state == "thinking" and not move:
            bright *= .75 + .25 * sin(TURN * t / 1.6)     # animations off: a gentle fade instead of a spin
        col, a = np.zeros((size, size, 3), f32), np.zeros((size, size), f32)      # col is premultiplied
        grey_rgb = np.array(rgb(GREY), f32)
        for k, (colour, at) in enumerate(PETALS):
            wob = lvl * (.65 + .35 * sin(t * (11 + 3 * k) + 2.1 * k)) if self.state == "speaking" and move else lvl
            ln = length * (1 + .02 * breathe) + (.17 if self.state == "speaking" else .05) * wob
            w = width * (1 + .05 * breathe) + (.075 if self.state == "speaking" else .05) * wob
            inner = .045 + dot * (1 + .5 * lvl) * 1.15
            r, off = arc(inner, max(ln, inner + 2 * w), w)
            mid, th = (inner + max(ln, inner + 2 * w)) / 2, at + self.angle
            # only the part of the picture this petal and its light can reach
            cx, cy, reach = mid * cos(th), CENTRE + mid * sin(th), (max(ln, inner + 2 * w) - inner) / 2 + .24
            i0, i1 = (int(max(0, min(size, (c - reach) / px + size / 2))) for c in (cx, cx + 2 * reach))
            j0, j1 = (int(max(0, min(size, (c - reach) / px + size / 2 + 2))) for c in (cy, cy + 2 * reach))
            part = np.s_[j0:j1, i0:i1]
            X, Y = x[part], y[part] - f32(CENTRE)
            u, v = X * f32(cos(th)) + Y * f32(sin(th)), Y * f32(cos(th)) - X * f32(sin(th))
            d = np.sqrt((u - f32(mid)) ** 2 + (np.abs(v) + f32(off)) ** 2) - f32(r)      # further of the two circles
            body = np.clip(.5 - d / px, 0, 1)
            base = np.array(rgb(colour), f32) * f32(1 - grey) + grey_rgb * f32(grey)
            # glass: lighter towards the tip and along one edge, deeper near the middle
            shade = .80 + .26 * np.clip(u / .95, 0, 1)
            shine = np.exp(-((v + f32(w * .45)) / f32(w * .33 + .01)) ** 2) * np.clip(-d / .07, 0, 1) * f32(.24 * (1 - grey))
            c = np.minimum(base * shade[..., None], 255)
            c = c + (255 - c) * shine[..., None]
            glow = np.exp(-np.maximum(d, 0) / .075) * (1 - body) * .26 * bright * f32(1 - grey) * fade[part]
            pa = np.maximum(body * min(bright, 1), glow)
            col[part] = c * pa[..., None] + col[part] * (1 - pa)[..., None]
            a[part] = pa + a[part] * (1 - pa)

        def cut(m):
            nonlocal col, a
            col, a = col * (1 - m)[..., None], a * (1 - m)

        def over(d, colour, strength):
            nonlocal col, a
            m = np.clip(.5 - d / f32(px), 0, 1) * f32(strength)
            col = np.array(rgb(colour), f32) * m[..., None] + col * (1 - m)[..., None]
            a = m + a * (1 - m)
        if dot > .01:
            over(np.hypot(x, y - CENTRE) - dot * (.8 + .75 * lvl), WHITE, min(dot / .08, 1))
        if slash > .01:
            across, along = np.abs(x + y - CENTRE * .6) / 2 ** .5, np.abs(x - y) / 2 ** .5
            cut(f32(slash) * np.clip(.5 - (np.maximum(across - .13, along - 1.0)) / f32(px), 0, 1))
            over(np.maximum(across - .06, along - .98), GREY, slash * .9)
        halo = max(ring, self.pulse)
        if halo > .01:
            over(np.abs(np.hypot(x, y - .05) - 1.08) - .045, AMBER, halo)
        if self.dot > .01:
            dd = np.hypot(x - .72, y - .78)
            cut(f32(self.dot) * np.clip(.5 - (dd - .27) / f32(px), 0, 1))
            over(dd - .18, AMBER, self.dot)
        out = np.empty((size, size, 4), np.uint8)
        out[..., :3] = np.minimum(col[..., ::-1] + .5, out_a := (a * 255 + .5)[..., None])
        out[..., 3] = out_a[..., 0].clip(0, 255)
        return out


class LayeredWindow:
    """Puts a premultiplied BGRA picture on a window with per-pixel transparency. Clear pixels let clicks through."""

    class _BLEND(ctypes.Structure):
        _fields_ = [("op", ctypes.c_byte), ("flags", ctypes.c_byte), ("alpha", ctypes.c_ubyte), ("fmt", ctypes.c_byte)]

    class _HEAD(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint32), ("w", ctypes.c_int32), ("h", ctypes.c_int32), ("planes", ctypes.c_uint16),
                    ("bits", ctypes.c_uint16), ("comp", ctypes.c_uint32), ("rest", ctypes.c_uint32 * 5)]

    def __init__(self, hwnd: int, size: int):
        from ctypes import wintypes as w
        self.hwnd, self.size = w.HWND(hwnd), size
        self.u, self.g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")      # own copies, so no one else's types change
        self.u.GetDC.restype = self.g.CreateCompatibleDC.restype = self.g.CreateDIBSection.restype = ctypes.c_void_p
        self.g.SelectObject.restype = ctypes.c_void_p
        self.g.CreateCompatibleDC.argtypes = [ctypes.c_void_p]
        self.g.CreateDIBSection.argtypes = [ctypes.c_void_p, ctypes.c_void_p, w.UINT, ctypes.c_void_p, ctypes.c_void_p, w.DWORD]
        self.g.SelectObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        self.g.DeleteObject.argtypes = self.g.DeleteDC.argtypes = [ctypes.c_void_p]
        self.u.UpdateLayeredWindow.argtypes = [w.HWND, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p, ctypes.c_void_p,
                                               ctypes.c_void_p, w.DWORD, ctypes.c_void_p, w.DWORD]
        style = self.u.GetWindowLongW(self.hwnd, -20)
        # layered, tool window (not in alt-tab), never takes focus
        self.u.SetWindowLongW(self.hwnd, -20, style | 0x80000 | 0x80 | 0x08000000)
        self.dc = self.g.CreateCompatibleDC(None)
        head = self._HEAD(ctypes.sizeof(self._HEAD), size, -size, 1, 32, 0)
        bits = ctypes.c_void_p()
        self.bmp = self.g.CreateDIBSection(self.dc, ctypes.byref(head), 0, ctypes.byref(bits), None, 0)
        self.old = self.g.SelectObject(self.dc, self.bmp)
        self.pixels = np.ctypeslib.as_array((ctypes.c_uint8 * (size * size * 4)).from_address(bits.value)).reshape(size, size, 4)

    def show(self, picture: np.ndarray) -> bool:
        from ctypes import wintypes as w
        self.pixels[:] = picture
        size, zero, blend = w.SIZE(self.size, self.size), w.POINT(0, 0), self._BLEND(0, 0, 255, 1)
        return bool(self.u.UpdateLayeredWindow(self.hwnd, None, None, ctypes.byref(size), self.dc, ctypes.byref(zero), 0,
                                               ctypes.byref(blend), 2))

    def close(self):
        if self.dc:
            self.g.SelectObject(self.dc, self.old)
            self.g.DeleteObject(self.bmp)
            self.g.DeleteDC(self.dc)
            self.dc = None
