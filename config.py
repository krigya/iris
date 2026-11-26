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

MEMORY_DIR = ROOT / "memory"
PROFILE_FILE = MEMORY_DIR / "profile.md"
NOTES_FILE = MEMORY_DIR / "notes.md"

MAX_TOKENS = 1024
MAX_HISTORY = 40          # messages kept in short-term memory
MAX_TOOL_ROUNDS = 6       # safety cap on tool loops per turn
