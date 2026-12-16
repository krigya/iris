# Iris - design decisions (don't undo these without a reason)

| Decision | Why |
|---|---|
| Ollama base URL is `http://127.0.0.1:11434`, never `localhost` | Windows tries IPv6 first and waits ~2 s per new connection. This was the cause of a 2.2 s brain delay. |
| Local Qwen calls send `thinking={"type": "disabled"}` | Ollama's Anthropic-compatible API ignores `think: false`; hidden reasoning added 2-9 s per reply. Measured with `bench.py`. |
| Brain is `qwen3-vl:8b-instruct` (not the default `qwen3-vl:8b`) | The default tag is the thinking variant, which can't turn thinking off and sometimes returned empty replies. |
| Current time + current window go in each user message, not the system prompt | Keeps the system prompt identical between calls so Ollama's prompt cache is reused. |
| Whisper `large-v3-turbo` on GPU | `small.en` misheard short commands ("open" -> "opened"). GPU contention was NOT the cause of the old delay (the localhost issue was). |
| Replies are streamed and spoken sentence by sentence; sentence split needs a space after punctuation | So she starts talking early, and "0.5772" isn't split at the decimal point. |
| `voice/speech_text.py` converts maths, decimals and times to words; brain also told to write for speech in voice mode | TTS read "1.00pm" as digits and equations badly. |
| Screen questions are detected by regex and the screenshot is sent straight to the vision brain | The 8B model said "let me take a look" and never called the tool; a separate describe-then-answer step lost details like tables. Only the newest screenshot is kept in history. |
| "Type / write / insert ... into ..." handled in code (generate text, then paste) | The 8B model wrote long text into its spoken reply instead of calling type_text. |
| Action-claim checker in `brain.py` | 8B model says "I've typed it" without calling a tool. |
| Typing uses clipboard paste (Ctrl+V) and restores the clipboard | Fast and handles any symbols. Refuses if the active window is the terminal. |
| Enter-type keys need `confirmed=true`; never sends/submits without asking | Safety. |
| No game input in Valorant, Overwatch 2, Fortnite, Rocket League etc. | Anti-cheat could ban his account. |
| Barge-in needs 0.5 s of speech at 2x the background level | 0.3 s made typing/coughs interrupt her. |
| Activity tracker is a separate process with a single-instance lock (port 47821) | Records even when Iris is closed; Iris only tracks if the standalone tracker isn't running. |
| Telegram, not iMessage | iMessage needs an always-on Mac (BlueBubbles). Telegram is free with no public URL. |
| Never train on Claude outputs | Anthropic's terms forbid using outputs to train competing models. Use a big open model (Apache/OpenMDW-licensed) as a distillation teacher instead. |
| Hosted models via API, not a rented 24/7 GPU server | 24/7 GPU (~$600+/month) vs pennies per month via API at Iris's usage. |
| Speed is sacred | Everyday replies must stay ~1-1.5 s; big models only for hard requests. |
| Deliver code as zips of only changed files, extracted to C:\dev | Never ship `.env`, `memory/`, `index_folders.txt` or his personal edits. |
| Quitting Iris unloads the models (keep_alive=0) | OLLAMA_KEEP_ALIVE=-1 otherwise keeps ~6-10 GB of VRAM in use after Iris closes. |
| `memory/profile.md` is not in git; `profile.example.md` is | Repo is public. |
| Fast-path skills (`skills/`) answer time/date, timers, volume, media keys and "which model" in code before the brain | No LLM call: replies in milliseconds and can't hallucinate. Strict whole-sentence regexes, so anything more complex still goes to the brain. Skill turns are added to brain history so follow-ups work. |
| Bare "stop", "continue", "back", "next" are NOT media skills | They also mean "stop walking" (game_action) or "carry on". Need "stop the music", "next song" etc. |
| Media/volume keys refused from Telegram (`remote=True`) and in anti-cheat games | Same rules as hands. Media keys can't send or submit, so no confirmation needed. |
| Timers persist in `memory/timers.json`, written atomically on every set/cancel/ring; loaded once, lazily | Survive restarts. Lazy load means a timer set before the voice loop starts can't overwrite saved ones. |
| Missed timers (ended while Iris was off) announced only if under 6 h old | Hearing about yesterday's pasta timer is noise. |
| Timer Telegram ring uses the Bot API directly (`integrations/notify.py`), on its own thread | Works whether or not the Telegram bridge is running, adds no packages, never delays the spoken ring. |
