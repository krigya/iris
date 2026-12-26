"""Starter tools. Copy this pattern for every new ability.
(No time tool: the current time is already in Iris's instructions, so she never needs a round trip for it.)"""
import os
import subprocess
import webbrowser

import config
from . import tool


@tool(
    "remember",
    "Save something lasting that Agastya just told you (goal, deadline, preference, person, project, event).",
    {"fact": {"type": "string", "description": "The fact, written as one short sentence. Only what he said."},
     "kind": {"type": "string", "description": "about, goal, person, likes, project or event."}},
    ["fact"],
)
def remember(fact: str, kind: str = "about"):
    from memory import store
    return "Saved." if store.add(fact, kind) else "You already knew that."


@tool(
    "recall",
    "Search everything you remember: saved memories, your diary and what he said in past chats. Use when he asks "
    "about something from before ('what did I say about...', 'when did I tell you...', 'do you remember...').",
    {"query": {"type": "string", "description": "The key words, e.g. 'quantum exam' or 'tutoring'."}},
    ["query"],
)
def recall(query: str):
    from memory import store
    found = store.recall(query)
    return "\n".join(found) if found else "Nothing found. Say you don't have anything about that; don't guess."


@tool(
    "open_website",
    "Open a website in Google Chrome.",
    {"url": {"type": "string", "description": "Full URL, e.g. https://www.youtube.com"}},
    ["url"],
)
def open_website(url: str):
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    if os.path.exists(chrome):
        subprocess.Popen([chrome, url])
        return f"Opened {url} in Chrome."
    webbrowser.open(url)
    return f"Chrome not found, opened {url} in the default browser instead."
