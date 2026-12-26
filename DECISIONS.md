# Iris - design decisions (don't undo these without a reason)

| Decision | Why |
|---|---|
| Ollama base URL is `http://127.0.0.1:11434`, never `localhost` | Windows tries IPv6 first and waits ~2 s per new connection. This was the cause of a 2.2 s brain delay. |
| Local Qwen calls send `thinking={"type": "disabled"}` | Ollama's Anthropic-compatible API ignores `think: false`; hidden reasoning added 2-9 s per reply. Measured with `bench.py`. |
| Brain is `qwen3.5:4b` (since 26 Dec 2026; was `qwen3-vl:8b-instruct`) | Same score on `replay.py` (120 of 126 each) at about 4.2 GB of GPU memory instead of 8.0. The 9B scored no better, Gemma 4 E4B claimed actions without doing them, and Gemma 4 26B needed 14 GB of normal memory. |
| Current time + current window go in each user message, not the system prompt | Keeps the system prompt identical between calls so Ollama's prompt cache is reused. |
| Whisper `large-v3-turbo` on GPU | `small.en` misheard short commands ("open" -> "opened"). GPU contention was NOT the cause of the old delay (the localhost issue was). |
| Replies are streamed and spoken sentence by sentence; sentence split needs a space after punctuation | So she starts talking early, and "0.5772" isn't split at the decimal point. |
| `voice/speech_text.py` converts maths, decimals and times to words; brain also told to write for speech in voice mode | TTS read "1.00pm" as digits and equations badly. |
| Screen questions are detected by regex and the screenshot is sent straight to the vision brain | The 8B model said "let me take a look" and never called the tool; a separate describe-then-answer step lost details like tables. Only the newest screenshot is kept in history. |
| "Type / write / insert ... into ..." handled in code (generate text, then paste) | The 8B model wrote long text into its spoken reply instead of calling type_text. |
| Action-claim checker in `brain.py` | 8B model says "I've typed it" without calling a tool. |
| Typing uses clipboard paste (Ctrl+V) and restores the clipboard | Fast and handles any symbols. Refuses if the active window is the terminal. |
| Enter-type keys are held in code (`tools/confirm.py`) until he says or clicks yes; an unanswered one expires after 60 s, and anything other than yes drops it | Safety. The model used to set `confirmed=true` itself, so it could approve its own request. |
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
| Volume goes through the Windows mixer (`pycaw`), play/pause and "what's playing" through Windows' media controls (WinRT); media keys only as the fallback | Exact levels ("set it to 30" is one call, not 65 key presses), "mute"/"pause" never toggle the wrong way, per-app volume. All calls on one worker thread with a 1.5 s timeout so a stuck driver can't freeze her. |
| Read-only media questions ("what's playing", "what's the volume") work from Telegram and in anti-cheat games; changes still don't | They press nothing and change nothing. The anti-cheat rule stays for every change, even though pycaw isn't simulated input, to keep one simple rule. |
| "Lock my PC" works from Telegram | Locking only removes access; "I left my PC unlocked" is exactly when he'd ask from his phone. |
| Per-app volume only for named apps (Spotify, Discord, Chrome, Edge, Firefox, VLC, Teams, Steam); "YouTube" means the whole system | A YouTube tab could be in any browser. If the named app has no audio, she says so instead of changing the master volume. |
| Screenshots only ever go to the vision slot | One rule to reason about: a hosted smart model never sees the screen unless he makes it the vision model too. |
| Old thinking blocks are dropped between turns, and the system prompt is fixed within a turn | Newer Claude models reject thinking whose earlier context changed; `remember` changes the prompt. |
| Quit and sleep must match the whole request | Matching anywhere closed her on ordinary questions. |
| She never says "Iris" or "wake up" aloud in fixed lines | The mic hears them and she wakes or answers herself. |
| Echo check needs her words AND speech starting within 0.3 s of hers | He may repeat a phrase she suggested; that's a real request. |
| Typing by code skips questions, and never runs from the phone | "How do I write a loop" must not paste into his document. |
| Voice and the chat window share one path (`session.py`), one request at a time; typing interrupts her | One history, one set of rules, and she never talks over herself. |
| Typed messages have the same permissions as voice. Pressing Enter in the chat box is never a yes for another app | He's at the PC. Telegram restrictions apply only to `remote=True`. |
| Typed messages carry a "this is read, not heard" note instead of a different system prompt | A second system prompt would make Ollama re-read everything and slow the next spoken reply. |
| Hands and screenshots use the last window that wasn't Iris (`tools/window.py`) | Her chat window is in front while he types, so "type this here" would paste into the chat box. |
| The orb stays visible (dim) when idle and takes clicks; subtitles still let clicks through; both the orb and pop-ups stay out of full-screen apps | Left-click opens the chat, and a game must never lose focus. |
| Formulae in the chat are Unicode (x², ∫, √) | Needs no extra package; typeset maths would mean adding matplotlib. |
| Iris starts `ollama serve`, not the Ollama tray app | The tray app updates and restarts itself; on 26 Dec it did that mid-question and she looked frozen for over a minute. |
| His window isn't mentioned to the model at all for greetings and small talk | The 8B model comments on it ("You're in File Explorer...") even when told not to. |
| The icon is three petals (Bloom), not an eye | His pick. "Iris" is just a name, so nothing needs to look like an eye. |
| Icons are drawn per size in `icon.py`, not shrunk | Small sizes need fatter petals to be readable. |
| The orb reads the latest sound level when it draws (`levels.py`); audio threads only store a value | Animation can never hold up sound or speech. |
| The orb is its own per-pixel transparent window (`UpdateLayeredWindow`), not Tk's one-colour transparency | Smooth edges and soft light on any wallpaper, with no new package. |
| The brain can use the instant skills through one tool, `quick_command` | Wordings nobody thought of ("buzz me in 5 minutes") used to get "I can't set a timer". One tool with plain commands is easier for the 8B model than a dozen, and the skill code still makes the decisions. |
| Diary entries only keep names found in that day's data, and nearly empty days are written by code | On 22 Dec the 8B model turned 4 minutes of a game into a project, an assignment and a meeting, then "remembered" them. |
| The model only suggests memories; code accepts one only if its quote is in his messages and it adds no new detail | A small model invents. A false memory is worse than a missing one, because she repeats it for months. |
| What she knows in every prompt has a fixed size; everything else is searched | Memory can grow for years without slowing replies or pushing the conversation out of the context window. |
| Diary entries are "recent" by date, not by position | The 21 Dec entry was read as Christmas Day. |
| Whisper runs as `int8_float16` | Same words and speed as `float16`, 1.1 GB instead of 2.35. |
| Thinking stays off, even for hard questions | On the 4B it took 13 s instead of 3 s and scored no better. |
| Iris asks Windows for full speed (`speed.py`) | Windows slows background programs: her voice took 2.25 s a sentence instead of 0.24 s. |
| Clear requests are done in code (open, search, sums, look-ups) before the brain | It raised both models from about 84% to 95%, more than any change of model did. |
| The brain's GPU memory is freed during full-screen games | He games on the same card. She loads again when asked or when the game ends. |
| Change the model only if `replay.py --runs 2` says it's as good | Some of its questions were used to fix bugs, so 95% is a comparison, not a promise about new requests. |
| Code is written by `qwen3-vl:8b-instruct`, loaded in place of the 4B only for that | On 12 graded problems the 8B got 83% against 58% for the 4B (62% even when it fixed its own errors); Qwen2.5-Coder 7B got 75%. Together they'd need 12 GB, so they swap: 7.9 GB while coding, 4.2 GB otherwise. |
| She runs her own code before showing it, but only maths and data code, never files, network or other programs | It's generated by a small model. The block list keeps accidents out; it is not a security boundary against hostile code. |
| Passing her own checks is reported as exactly that, never as "correct" | Her checks were wrong or too weak about one time in six. |
| She uses the Windows default mic unless it's a phone-webcam app, and says so when a mic is completely silent | The default had become Iriun Webcam, which sends silence, so she seemed to ignore him. She doesn't switch between real mics by herself: a wrong guess would be harder to notice. |
