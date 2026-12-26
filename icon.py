"""Iris's icon: three petals. Drawn separately for each size (small ones get fatter petals) and each tray state.
States differ by shape as well as colour. The files in assets/ are made by assets/make_icon.py."""
from functools import lru_cache
from math import cos, pi, sin, sqrt

import numpy as np
from PIL import Image

from palette import AMBER, CYAN, GREY, INDIGO, VIOLET, WHITE, rgb

PETALS = ((CYAN, -pi / 2), (INDIGO, pi / 6), (VIOLET, 5 * pi / 6))
CENTRE = .19                      # the flower sits a little low so it looks centred
LOOKS = {"listening": "listening", "error": "error", "no mic": "muted", "asleep": "closed", "loading": "closed"}


def shape(size: int, closed: bool = False) -> tuple[float, float, float]:
    """(inner tip, outer tip, half width) of a petal, where the icon is 2 units wide."""
    inner, width = (.07, .37) if size <= 20 else (.06, .335) if size <= 32 else (.045, .295)
    return inner, .99, width * .45 if closed else width


def arc(inner: float, outer: float, width: float) -> tuple[float, float]:
    """A petal is where two circles cross: (their radius, how far each centre is from the petal's middle)."""
    half = (outer - inner) / 2
    r = (half ** 2 + width ** 2) / (2 * width)
    return r, r - width


@lru_cache(maxsize=64)
def draw(size: int, look: str = "normal") -> Image.Image:
    ss = 8 if size <= 128 else 4
    n = size * ss
    y, x = (np.mgrid[0:n, 0:n] + .5) / n * 2 - 1
    alpha, col = np.zeros((n, n)), np.zeros((n, n, 3))

    def paint(where, colour):
        alpha[where], col[where] = 1, rgb(colour)

    inner, outer, width = shape(size, closed=look == "closed")
    r, off = arc(inner, outer, width)
    mid = (inner + outer) / 2
    for colour, t in PETALS:
        u, v = x * cos(t) + (y - CENTRE) * sin(t), -x * sin(t) + (y - CENTRE) * cos(t)
        petal = (np.hypot(u - mid, v - off) < r) & (np.hypot(u - mid, v + off) < r)
        paint(petal, GREY if look in ("muted", "closed") else colour)
    if look == "listening":                              # wide awake: a bright centre
        d = np.hypot(x, y - CENTRE)
        gap, dot = (.36, .25) if size <= 24 else (.29, .21)
        alpha[d < gap] = 0
        paint(d < dot, WHITE if size > 64 else CYAN)
    elif look == "muted":                                # a slash, with a gap either side so it reads when tiny
        d, along = np.abs(x + y) / sqrt(2), np.abs(x - y) / sqrt(2)
        w = .11 if size <= 32 else .075
        alpha[d < w * 2.1] = 0
        paint((d < w) & (along < 1.02), GREY)
    elif look == "error":
        d = np.hypot(x - .66, y - .66)
        alpha[d < .42] = 0
        paint(d < .32, AMBER)
    pre = np.dstack([col * alpha[..., None], alpha * 255]).reshape(size, ss, size, ss, 4).mean((1, 3))
    a = pre[..., 3:] / 255                               # shrunk with premultiplied alpha, so there's no dark fringe
    return Image.fromarray(np.dstack([pre[..., :3] / np.maximum(a, 1e-6), pre[..., 3]]).clip(0, 255).round()
                           .astype("uint8"), "RGBA")


def for_state(state: str, size: int) -> Image.Image:
    return draw(size, LOOKS.get(state, "normal"))


def svg() -> str:
    inner, outer, width = shape(256)
    r, _ = arc(inner, outer, width)
    k = 128                                              # 2 units -> 256
    paths = []
    for colour, t in PETALS:
        (x0, y0), (x1, y1) = ((k + k * d * cos(t), k + k * (CENTRE + d * sin(t))) for d in (inner, outer))
        paths.append(f'  <path fill="{colour}" d="M{x0:.2f} {y0:.2f}A{r * k:.2f} {r * k:.2f} 0 0 1 {x1:.2f} {y1:.2f}'
                     f'A{r * k:.2f} {r * k:.2f} 0 0 1 {x0:.2f} {y0:.2f}Z"/>')
    return ('<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 256 256" role="img" aria-label="Iris">\n'
            + "\n".join(paths) + "\n</svg>\n")
