"""Open installed apps (Start menu apps, Store apps, Steam games, desktop shortcuts)."""
import difflib
import glob
import json
import os
import re
import subprocess
import threading

from . import tool

_apps: dict[str, tuple[str, str]] = {}      # display name -> ("appid" | "file", target)
_ready = threading.Event()
ALIASES = {"vs code": "visual studio code", "vscode": "visual studio code", "code": "visual studio code",
           "val": "valorant", "rl": "rocket league", "ow": "overwatch", "ow2": "overwatch 2",
           "epic": "epic games launcher", "file explorer": "file explorer", "settings": "settings"}
_JUNK = ("uninstall", "readme", "help", "documentation", "release notes", "manual", "website", "support")


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9 ]", "", s.lower()).strip()


def _load():
    apps = {}
    try:   # every app in the Start menu, including Store apps and Steam games
        out = subprocess.run(
            ["powershell", "-NoProfile", "-Command", "Get-StartApps | ConvertTo-Json -Compress"],
            capture_output=True, text=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        ).stdout
        data = json.loads(out) if out.strip() else []
        for a in [data] if isinstance(data, dict) else data:
            apps[a["Name"]] = ("appid", a["AppID"])
    except Exception as e:
        print(f"[apps] couldn't read Start menu apps: {e}")

    desktops = [os.path.expandvars(r"%OneDrive%\Desktop"), os.path.expanduser(r"~\Desktop"),
                os.path.expandvars(r"%PUBLIC%\Desktop")]
    for d in desktops:
        for f in glob.glob(os.path.join(d, "*.lnk")) + glob.glob(os.path.join(d, "*.url")):
            apps.setdefault(os.path.splitext(os.path.basename(f))[0], ("file", f))

    _apps.clear()
    _apps.update({k: v for k, v in apps.items() if not any(j in k.lower() for j in _JUNK)})
    _ready.set()


threading.Thread(target=_load, daemon=True).start()      # load in the background at startup


def best_matches(query: str, n: int = 5):
    q = _norm(query)
    q = ALIASES.get(q, q)
    scored = []
    for name in _apps:
        nn = _norm(name)
        if nn == q:
            score = 1.0
        elif nn.startswith(q) or q.startswith(nn):
            score = 0.9
        elif q in nn:
            score = 0.85 - len(nn) / 1000
        elif all(w in nn for w in q.split()):
            score = 0.8
        else:
            score = difflib.SequenceMatcher(None, q, nn).ratio() * 0.75
        scored.append((score, name))
    scored.sort(reverse=True)
    return scored[:n]


@tool(
    "open_app",
    "Open an installed application or game on Agastya's PC (e.g. Discord, Steam, Spotify, Valorant, "
    "VS Code, Rocket League). Use this for apps; use open_website only for websites.",
    {"name": {"type": "string", "description": "The app's name, e.g. 'Discord'."}},
    ["name"],
)
def open_app(name: str):
    _ready.wait(timeout=30)
    matches = best_matches(name)
    if not matches or matches[0][0] < 0.6:
        close = ", ".join(n for _, n in matches[:3]) or "nothing similar"
        return f"No app called '{name}' found. Closest: {close}."
    app = matches[0][1]
    kind, target = _apps[app]
    if kind == "appid":
        subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{target}"])
    else:
        os.startfile(target)
    return f"Opened {app}."


@tool("list_apps", "List installed apps whose names contain some text (use if open_app can't find one).",
      {"contains": {"type": "string", "description": "Text to look for, e.g. 'steam'."}}, ["contains"])
def list_apps(contains: str):
    _ready.wait(timeout=30)
    hits = [n for n in _apps if _norm(contains) in _norm(n)]
    return ", ".join(sorted(hits)[:30]) or "None found."
