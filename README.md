# Iris

A hands-free, JARVIS-style voice assistant that runs **entirely on my own PC**: local speech recognition, a local vision-language model as the brain, local text-to-speech, and tools that let her see the screen, find files, read my timetable and type for me.

<!-- DEMO: drag demo.mp4 into this file on github.com and the link appears here -->
> Demo clip coming soon.

## Highlights
- **~1.2–1.5 s** from the end of my sentence to her first spoken word, fully local on one RTX 5070 Ti.
- Wake word anywhere in a sentence ("…what's due this week, Iris?"), 5 s follow-ups without the name, and barge-in (talk over her to interrupt).
- Sees the screen: screen questions send a screenshot straight to the vision model.
- Remembers: a profile, saved notes, conversation logs and an auto-written daily diary.
- Knows what I'm doing: an always-on activity tracker stamps every message with the time and current app/window.
- Acts, safely: opens apps/sites/files/chats, types text and LaTeX, presses shortcuts, but never sends or submits without asking.
- Text her from my phone over Telegram (owner-locked; keyboard/typing tools are blocked remotely).

## How it works
```
 mic ──► faster-whisper (large-v3-turbo, GPU) ──► wake word / sleep / quit rules
                                                          │
                                                          ▼
          tray + orb UI ◄── Brain (brain/brain.py) ──► tools/ (files, apps, screen,
                │           Qwen3-VL 8B via Ollama       schedule, hands, memory)
                ▼           (Anthropic SDK, streamed)
 speaker ◄── Kokoro TTS, sentence by sentence
```
Every interface (orb app, terminal voice, text chat, Telegram) talks to the same `Brain`, so Iris is one assistant everywhere.

### Engineering notes
The interesting problems were latency and reliability with a small (8B) local model. A few that mattered (full list in [DECISIONS.md](DECISIONS.md)):

| Problem | Fix |
|---|---|
| 2.2 s added to every reply | `localhost` made Windows try IPv6 first; use `127.0.0.1`. Found with `bench.py`. |
| Hidden reasoning added 2–9 s | Use the `-instruct` model tag and send `thinking: disabled`. |
| Prompt cache never reused | Time and current window go in the user message, so the system prompt is byte-identical between calls. |
| She waited for the whole reply before speaking | Stream tokens and speak sentence by sentence (without splitting "0.5772" at the decimal point). |
| Model claimed "I've typed it" without calling a tool | A checker in `brain.py` spots action claims with no action tool call and forces a retry. |
| TTS read "13:00" and equations badly | `voice/speech_text.py` turns maths, decimals and times into words. |

## Run it (Windows 11, Python 3.12, NVIDIA GPU)
```powershell
cd C:\dev\iris
py -3.12 -m venv .venv
.venv\Scripts\activate
python -m pip install -r requirements.txt
copy .env.example .env
copy memory\profile.example.md memory\profile.md
ollama pull qwen3-vl:8b-instruct
python voice_main.py            # terminal version, prints latency lines
python install_iris.py          # 'Iris' shortcut: tray icon + floating orb, no terminal
```
Set `OLLAMA_KEEP_ALIVE=-1` and `OLLAMA_CONTEXT_LENGTH=8192` as user environment variables so the model stays loaded. Quitting Iris (tray menu or "Iris, shut down") unloads it again, so the GPU is free for games.

## Layout
| Path | What |
|---|---|
| `brain/` | model calls, tool loop, routing, prompts, action-claim checker |
| `voice/` | mic + barge-in, whisper STT, Kokoro/Piper TTS, conversation loop |
| `tools/` | everything Iris can do; add one with the `@tool` decorator |
| `memory/` | profile, notes, file index (SQLite FTS), activity tracker, daily diary |
| `integrations/` | calendars (.ics), Google, Telegram |
| `iris_app.py` | tray icon + orb (normal use) |
| `voice_main.py` / `main.py` | terminal voice / text versions (debugging) |
| `bench.py`, `bench_voice.py` | latency benchmarks |

## Roadmap
See [ROADMAP.md](ROADMAP.md). Next: a model switchboard (fast / smart / vision slots, each local or hosted), benchmarking models on real tasks, then an n8n morning briefing.
