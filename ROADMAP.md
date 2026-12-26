# Iris - roadmap

## Done
- Phase 1: text brain, profile, tools, memory
- Phase 2: hands-free voice, follow-ups, interruptions, Kokoro voice, speed work (~1.2 s)
- Phase 3: file index, screen vision, activity tracker (always-on), daily diary
- Phase 4 (partial): UCL timetable + Moodle deadlines, app launcher, hands (typing/LaTeX/shortcuts/games), Telegram texting
- Out of the terminal: tray icon + floating orb + auto-start

## Next
| # | Stage | Outcome |
|---|---|---|
| 0 | Tidy up | Commit, README + demo clip, "Quit Iris" also frees the GPU (`ollama stop`). **Done except: demo clip, rebuild `integrations/telegram.py`** |
| 1 | Model switchboard | fast / smart / vision slots in `.env`, each can be local Ollama, OpenRouter (e.g. Nemotron 3.5 Lightning) or Claude; automatic routing. **Done; hosted models not yet tried with real keys** |
| 2 | Benchmark and pick | Compare models on his real tasks: first-word latency, correct tool use, fake-action rate |
| 3 | n8n morning briefing | 8am Telegram + spoken: lectures, deadlines, unread email |
| 4 | Email watcher + deadline nudges | Important emails summarised on arrival; "due in 24h" warnings; Gmail via n8n |
| 5 | Tailscale + dashboard | Small Iris web page reachable from his phone |
| 6 | Phone calls | Twilio UK number (needs Regulatory Compliance bundle / ID check), Conversation Relay, n8n decides urgency |
| 7 | v2 with friends | Server (brain, memory, n8n, Telegram) + desktop agents (voice, screen, hands, files); per-user accounts and memory; shared repo with roles |
| 8 | Iris's own model | Distil a large open model into the 8B on Iris tool-use data + real logs; LoRA via Unsloth; measure before/after |

## Later / wishlist
- Opus/hands-on mode: Iris says when a task is too big and to switch to Claude directly
- UCL Outlook email (may be blocked by IT)
- Nemotron 3 Nano Omni (audio+video+image) as a server-side brain for v2
