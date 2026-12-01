# Iris

A JARVIS-style personal AI assistant that lives on my PC. Claude is the brain;
everything else (memory, tools, voice, phone) is built around it.

## Architecture
```
interfaces (terminal / voice / phone)
            │
         brain/      ← Claude API, model routing, tool loop
        ┌───┴───┐
    memory/   tools/
```
Every interface talks to the same `Brain`, so Iris is one assistant everywhere.

## Roadmap
- [x] Phase 0 – setup
- [x] Phase 1 – text brain, profile, tools
- [x] Phase 2 – voice (wake word, faster-whisper, Piper)
- [x] Phase 3 – file index, activity log
- [x] Phase 4 – calendar, email, more tools
- [ ] Phase 5 – two-way phone calls (Twilio Conversation Relay)
- [ ] Phase 6 – polish
- [ ] Phase 7 -long-term memory

## Setup (Windows)
```powershell
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env      # then paste your API key into .env
python main.py
```

## Adding a tool
Create a function in `tools/` with the `@tool` decorator and import the module in
`tools/__init__.py`. Iris can use it immediately.
