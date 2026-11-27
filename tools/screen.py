"""Screen vision: Iris takes a screenshot only when asked and has a vision model read it."""
import base64
import ctypes
import io
import os
import re
import sys

import anthropic

import config
from . import tool

VISION_MODEL = os.getenv("IRIS_VISION_MODEL") or ("qwen3-vl:8b-instruct" if config.BASE_URL else config.SMART_MODEL)
MAX_SIDE = int(os.getenv("IRIS_SCREEN_MAX", "1920"))     # screenshot is shrunk to this many pixels
_client = None

if sys.platform == "win32":
    try:
        ctypes.windll.shcore.SetProcessDpiAwareness(2)   # true pixel coordinates on scaled displays
    except Exception:
        pass


def active_window():
    """(title, centre_x, centre_y) of the window you're using."""
    if sys.platform != "win32":
        return "", 0, 0
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    hwnd = user32.GetForegroundWindow()
    n = user32.GetWindowTextLengthW(hwnd)
    buf = ctypes.create_unicode_buffer(n + 1)
    user32.GetWindowTextW(hwnd, buf, n + 1)
    r = wintypes.RECT()
    user32.GetWindowRect(hwnd, ctypes.byref(r))
    return buf.value, (r.left + r.right) // 2, (r.top + r.bottom) // 2


def screenshot_b64(cx: int, cy: int) -> str:
    """JPEG of the monitor containing point (cx, cy), base64-encoded."""
    import mss
    from PIL import Image
    with mss.mss() as s:
        mons = s.monitors[1:]
        mon = next((m for m in mons if m["left"] <= cx < m["left"] + m["width"]
                    and m["top"] <= cy < m["top"] + m["height"]), mons[0])
        shot = s.grab(mon)
    img = Image.frombytes("RGB", shot.size, shot.bgra, "raw", "BGRX")
    return encode(img)


def encode(img) -> str:
    img = img.convert("RGB")
    img.thumbnail((MAX_SIDE, MAX_SIDE))
    buf = io.BytesIO()
    img.save(buf, "JPEG", quality=85)
    return base64.b64encode(buf.getvalue()).decode()


# Things that clearly mean "look at my screen" - Iris looks automatically instead of relying on the model.
SCREEN_INTENT = re.compile(
    r"\b(on (my|the) screen|my screen|the screen|screen|on here|what am i looking at|look at (this|that|my)|"
    r"(have|take) a (look|peek)|look (again|now)|check (it|this|that) (again|now)|can you see|this (error|question|code|page|problem|equation|window|tab|graph|diagram|message|bug))\b",
    re.IGNORECASE)


def capture():
    """(window_title, jpeg_base64) of the screen you're working on."""
    title, cx, cy = active_window()
    return title, screenshot_b64(cx, cy)


def brain_sees_images() -> bool:
    """True when the brain model itself can see images, so screenshots go straight to it."""
    return VISION_MODEL in (config.FAST_MODEL, config.SMART_MODEL) or not config.BASE_URL


@tool(
    "look_at_screen",
    "Take a screenshot of Agastya's screen and look at it. Use ONLY when he asks about what's on his screen "
    "or wants help with what he's currently working on (e.g. 'what's this error', 'help me with this question', "
    "'what am I looking at').",
    {"question": {"type": "string", "description": "What to find out from the screen, in his words."}},
    ["question"],
)
def look_at_screen(question: str):
    global _client
    title, cx, cy = active_window()
    image = screenshot_b64(cx, cy)
    if _client is None:
        _client = anthropic.Anthropic(api_key=config.API_KEY, base_url=config.BASE_URL)
    extra = {"thinking": {"type": "disabled"}} if config.BASE_URL else {}
    resp = _client.messages.create(
        model=VISION_MODEL,
        max_tokens=900,
        **extra,
        messages=[{"role": "user", "content": [
            {"type": "image", "source": {"type": "base64", "media_type": "image/jpeg", "data": image}},
            {"type": "text", "text": (
                f"This is a screenshot of the user's screen. The active window is titled '{title}'.\n"
                f"Their request: {question}\n"
                "Answer it precisely. Transcribe any relevant text, code, equations or error messages "
                "EXACTLY as shown, then explain what you see.")},
        ]}],
    )
    seen = "".join(b.text for b in resp.content if b.type == "text").strip()
    return f"Active window: {title}\nScreen analysis:\n{seen}"
