# Iris - status (as of 12 Dec 2026)

Iris is Agastya's Jarvis-style voice assistant running on his Windows PC. Repo: github.com/krigya/iris (C:\dev\iris).

## Setup
- Windows 11, HP OMEN 35L, RTX 5070 Ti 16 GB. Python 3.12 venv at C:\dev\iris\.venv.
- Use `python -m pip ...` (Smart App Control blocks pip.exe).
- Brain: Ollama `qwen3-vl:8b-instruct` (vision + tools) via the Anthropic SDK at `http://127.0.0.1:11434`, thinking disabled.
- Ollama env: `OLLAMA_KEEP_ALIVE=-1`, `OLLAMA_CONTEXT_LENGTH=8192`.
- Voice: faster-whisper `large-v3-turbo` on GPU; Kokoro TTS (`af_heart`, American female); Piper/Windows voice as fallbacks.
- Launch: "Iris" shortcut -> `pythonw iris_app.py` (tray icon + floating orb). `voice_main.py` = terminal/debug version with latency lines. Log: `memory/iris.log`.
- Standalone activity tracker (`tracker.py`) starts at Windows login via Startup shortcut.

## What works
- Hands-free voice: "Iris, ..." anywhere in a sentence, 5 s follow-ups without the name, barge-in (0.5 s, 2x background), sleep/wake/quit by voice and tray.
- Latency ~1.2-1.5 s from end of speech to first spoken word (streaming sentence-by-sentence).
- Memory: `memory/profile.md`, `remember` tool -> `memory/notes.md`, conversation log `memory/conversations/`, daily diary `memory/daily/` (last 3 days in prompt).
- Every message is stamped with time + current app/window from the tracker.
- Tools: find/open/read files (SQLite FTS index of chosen folders, `index_folders.txt`), open_app, list_apps, open_website (Chrome), open_chat (WhatsApp Ctrl+F / Discord Ctrl+K), look_at_screen (auto when he mentions the screen; screenshot goes straight to the vision brain), what_was_i_doing, get_schedule + upcoming_deadlines (UCL timetable + Moodle .ics links in .env), type_text / insert_latex / press_keys / game_action ("hands").
- "Type/write/insert ... into ..." is handled by code (generate text, then paste) because the 8B model can't reliably pass long text to tools.
- Lie detector: if she claims an action but no action tool ran, code forces a retry.
- Telegram bridge (`integrations/telegram.py`): text Iris from phone; owner-locked; hands blocked remotely; screen questions send the screenshot.

## Known weaknesses
- 8B brain still invents abilities / makes maths slips; rules + checkers patch this.
- Gmail/Google Calendar code exists (`integrations/google.py`) but not set up (needs credentials.json). UCL Outlook not attempted (may need IT admin consent).
- Not yet built: n8n, phone calls, dashboard, multi-user.

## Stage 0 (tidy up)
- Quit (tray, "Iris, shut down", Ctrl+C in voice_main/main) now unloads the Ollama models (`brain/ollama.py`, keep_alive=0, falls back to `ollama stop`).
- README rewritten for the portfolio; `.env.example` matches the real Ollama setup.
- `memory/profile.md` untracked (public repo); template at `memory/profile.example.md`.
- Still to do: record demo clip; `integrations/telegram.py` was never committed.

## Fast-path skills (next-steps item 1 from the Osiris comparison)
- `skills/` runs before the brain: time, date, year, timers (set / check / cancel, several at once, ring by voice), volume up/down/set/mute, play/pause, next/previous track, "which model are you using".
- Replies go into brain history + the daily log, so the brain sees them for follow-ups. "A bit more" right after a volume change repeats it.
- `Brain.chat(..., remote=True)` blocks media/volume (for Telegram). Anti-cheat games block them too.
- Timers are saved to `memory/timers.json` (gitignored) and restored when the voice loop starts. Ones that ended while Iris was off are announced if under 6 h old ("finished while I was off, at ten past three"), older ones dropped.
- When a timer rings it also goes to Telegram (`integrations/notify.py`, plain Bot API, background thread). Needs `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` in `.env`; silently off without them.
- Tests: `python -m unittest tests.test_skills -v` (no mic/GPU/Ollama needed).

## Next up
Stage 1 (model switchboard). See ROADMAP.md.
