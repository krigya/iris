# Iris - status (as of 26 Dec 2026)

Iris is Agastya's Jarvis-style voice assistant running on his Windows PC. Repo: github.com/krigya/iris (C:\dev\iris).

## Setup
- Windows 11, HP OMEN 35L, RTX 5070 Ti 16 GB. Python 3.12 venv at C:\dev\iris\.venv.
- Use `python -m pip ...` (Smart App Control blocks pip.exe).
- Brain: Ollama `qwen3.5:4b` (vision + tools) via the Anthropic SDK at `http://127.0.0.1:11434`, thinking disabled.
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
- Telegram: only the timer ring exists (`integrations/notify.py`). The bridge for texting Iris (`integrations/telegram.py`) is **missing**: not on disk, in git, in the backup or in the old zips. `Brain.chat(..., remote=True)` is ready for it and blocks hands, volume and media.

## Known weaknesses
- 8B brain still invents abilities / makes maths slips; rules + checkers patch this.
- Gmail/Google Calendar code exists (`integrations/google.py`) but not set up (needs credentials.json). UCL Outlook not attempted (may need IT admin consent).
- Not yet built: n8n, phone calls, dashboard, multi-user.

## Stage 0 (tidy up)
- Quit (tray, "Iris, shut down", Ctrl+C in voice_main/main) now unloads the Ollama models (`brain/ollama.py`, keep_alive=0, falls back to `ollama stop`).
- README rewritten for the portfolio; `.env.example` matches the real Ollama setup.
- `memory/profile.md` untracked (public repo); template at `memory/profile.example.md`.
- Still to do: record demo clip; rebuild `integrations/telegram.py`.

## Fast-path skills (next-steps item 1 from the Osiris comparison)
- `skills/` runs before the brain: time, date, year, timers (set / check / cancel, several at once, ring by voice), volume up/down/set/mute, play/pause, next/previous track, "which model are you using".
- Replies go into brain history + the daily log, so the brain sees them for follow-ups. "A bit more" right after a volume change repeats it.
- `Brain.chat(..., remote=True)` blocks media/volume (for Telegram). Anti-cheat games block them too.
- Timers are saved to `memory/timers.json` (gitignored) and restored when the voice loop starts. Ones that ended while Iris was off are announced if under 6 h old ("finished while I was off, at ten past three"), older ones dropped.
- When a timer rings it also goes to Telegram (`integrations/notify.py`, plain Bot API, background thread). Needs `TELEGRAM_BOT_TOKEN` + `TELEGRAM_CHAT_ID` in `.env`; silently off without them.
- Media/volume (next-steps item 3): exact volume via the Windows mixer (`pycaw`): "set the volume to thirty five", "max volume", "what's the volume", "is it muted", steps of 10 / 4 ("a bit") / 20 ("a lot") with the new level spoken, turning up also unmutes. Per-app: "turn Spotify down", "set Discord to 20", "mute Chrome". "Mute"/"unmute" and "pause"/"play" are explicit, never toggles ("It's already paused"). "What's playing" / "what song is this" reads Windows' media controls (`winrt-Windows.Media.Control`). "Lock my PC" (also from Telegram). Falls back to media keys if the packages are missing.
- Tests: `python -m unittest tests.test_skills -v` (no mic/GPU/Ollama needed).

## Model switchboard (Stage 1)
- `models.py`: fast / smart / vision slots from `.env`, each `ollama/...`, `openrouter/...` or `claude/...`. The current `.env` still runs everything locally.
- Hard requests go to smart ("Give me a moment." first if it's a different model). If it fails, the fast model answers. Hosted providers are tested against a fake server only, not with real keys.

## Trust fixes (from the real logs)
- "Go sleep" / "I sleep" now sleep her. Quit and sleep must be the whole request, so "how do I quit vim" and "turn off the lights" don't close her (`voice/intent.py`).
- She no longer says her own wake word, and ignores her own voice in the mic and fillers like "mm-hmm" in follow-ups.
- Lie detector: understands curly apostrophes and more claims; if the retry still only claims it, she says she hasn't done it.
- "Turn it down to about 50", "main system volume", "it's too loud", "kill the music" are handled in code.
- Restored the "type ... into ..." code path, which was in this file but missing from the code.
- Tests: `python -m unittest tests.test_brain tests.test_voice tests.test_skills`

## Chat window
- Left-click the orb, tray > Chat, or Ctrl+Alt+I (`IRIS_CHAT_HOTKEY`). `chat_window.py` (Tkinter), `chat_format.py` (markdown and maths), `session.py` (the path shared with voice).
- Pinned above other windows by default (Pin button), except over full-screen apps. Her windows are kept out of her own screenshots.
- The text box has normal Windows shortcuts (`chat_edit.py`): Ctrl+Backspace, Ctrl+arrows, undo by word, right-click menu.
- After 6 s without an answer she says why. The first picture after the model loads took 25 s, so she reads a blank one in the background at startup.
- The desktop, tray and Alt+Tab no longer count as "File Explorer".
- Works with no mic, and carries on if the mic is unplugged (checks every 3 s for a new one).
- Skips phone-webcam "mics" (Iriun and similar) when there is a real one; `IRIS_MIC` picks one by name. If a mic sends nothing at all for 20 s she says so. The mic in use is in `iris.log`.
- Stop button, Confirm / Cancel, speaker toggle; size, position and toggle saved in `memory/ui.json`.
- Starts Ollama with her (while the speech models load), and again if it's off when he asks something. Skipped if every model is hosted.
- "Press enter" / "press ctrl+s" are handled in code (`skills/keys.py`); the 8B model claimed them without doing them. Failed claims are removed from her history so she stops copying them.
- Not yet tried by hand: unplugging a real mic, a full-screen game, 150% / 200% scaling, typing into a real document from the chat.
- Tests: add `tests.test_chat` to the command above.

## Any wording
- Texting style works ("can u put a 30s timer pls"). If no skill matches, the brain rewords the request and calls `quick_command` (`tools/quick.py`), which runs the same skill code with the same phone and game rules.

## Icon and orb
- Three petals (`icon.py`, `palette.py`, files in `assets/`). `python install_iris.py` remakes the shortcuts. The tray menu shows the running version.
- The orb (`orb.py`) follows the real mic and her real voice (`levels.py`). Drag it anywhere, click it to chat, hover to see what's wrong. Hidden over full-screen apps (`IRIS_ORB_IN_GAMES`). `orb_preview.py` shows every state.
- Tests: add `tests.test_orb`.

## Memory
- `memory/memories.md`: one line per thing she knows, readable and editable. The most valuable lines (1,500 characters at most) are in every prompt; the rest, the diary and old chats are found by `recall`.
- `memory/learn.py`: when a chat goes quiet she suggests what to keep; code only accepts it if it's made of his exact words. "Remember that...", "forget that" and "forget about..." are done in code.
- App times (`skills/usage.py`) come straight from the activity log, and she says so when nothing was recorded. Rocket League's own logs fill gaps. Controller play and full-screen video no longer count as idle.
- Old chat is trimmed by size, so it always fits the model's 8,192 tokens.
- All tests: `python run_tests.py`

## Speed and GPU (26 Dec)
- All of Iris uses about 5.5 GB of GPU memory (was about 10.4), and frees the brain's share in full-screen games (`brain/gpu.py`).
- Voice starts 1.1 to 1.5 s after he stops talking.
- `python replay.py --runs 2 --show` scores her on realistic requests with every action faked; `--model ollama/...` compares models.

## His day
- Reminders, weather (`IRIS_CITY`), morning briefing, "undo that", "actually make it 30", exact sums. She restarts herself after a crash.
- **Moodle's calendar link returns 403**, so deadlines don't work until he makes a new one.
- Windows startup is switched off for Iris and the tracker since 11 Dec, so nothing is recorded unless Iris is open.

## Coding
- "Write a python function that...": she writes it, runs it and fixes errors up to 3 times (`brain/coder.py`), and says what was and wasn't checked. "Make it faster" changes the same code for 15 minutes. By voice, the code goes to the chat window.
- `IRIS_CODE_MODEL` is loaded only for this and swapped out after 45 s. In a full-screen game she uses the small model instead.
- Weak spots: closed 3D meshes (0 of 12) and expression parsers. Always check physics code.

## Next up
Try all of this by hand (mic, a real game). Then better hearing: end-of-speech detection and echo cancellation.
