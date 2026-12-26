"""Central config. Everything else imports from here."""
import os
from pathlib import Path
from dotenv import load_dotenv

ROOT = Path(__file__).parent
load_dotenv(ROOT / ".env")

API_KEY = os.getenv("ANTHROPIC_API_KEY")
BASE_URL = os.getenv("ANTHROPIC_BASE_URL")
FAST_MODEL = os.getenv("IRIS_FAST_MODEL", "claude-haiku-5-5")
SMART_MODEL = os.getenv("IRIS_SMART_MODEL", "claude-sonnet-5-5")

VISION_MODEL = os.getenv("IRIS_VISION_MODEL") or SMART_MODEL
CODE_MODEL = os.getenv("IRIS_CODE_MODEL") or FAST_MODEL      # loaded only while she writes code, then unloaded
# What the values mean (providers, API keys, fallbacks): models.py

MEMORY_DIR = ROOT / "memory"
PROFILE_FILE = MEMORY_DIR / "profile.md"
NOTES_FILE = MEMORY_DIR / "notes.md"

BRIEFING = os.getenv("IRIS_BRIEFING", "1") != "0"               # weather, timetable and deadlines when he first sits down
CHAT_HOTKEY = os.getenv("IRIS_CHAT_HOTKEY", "ctrl+alt+i")     # opens the chat window from anywhere; blank = off
ORB_IN_GAMES = os.getenv("IRIS_ORB_IN_GAMES", "hide")            # over a full-screen app: "hide" or "still"
UI_FILE = MEMORY_DIR / "ui.json"                               # window size, position and the speaker toggle

MAX_TOKENS = 2048         # a limit, not a target: worked maths answers were being cut off at 1024
HISTORY_CHARS = 9000      # ~2,500 tokens of chat: with her instructions, a screenshot and a reply it still fits in 8,192
MAX_HISTORY = 40          # messages kept in short-term memory
MAX_TOOL_ROUNDS = 6       # safety cap on tool loops per turn


def log(msg: str):
    """Print and append to memory/iris.log (the orb version has no terminal, so this is where errors go)."""
    from datetime import datetime
    print(msg)
    try:
        with open(MEMORY_DIR / "iris.log", "a", encoding="utf-8") as f:
            f.write(f"{datetime.now():%Y-%m-%d %H:%M:%S} {msg}\n")
    except Exception:
        pass
