"""Starter tools. Copy this pattern for every new ability."""
import webbrowser
from datetime import datetime

import config
from . import tool


@tool("get_time", "Get the current local date and time.")
def get_time():
    return datetime.now().strftime("%A %d %B %Y, %H:%M:%S")


@tool(
    "remember",
    "Save a durable fact about Agastya to long-term memory (deadlines, preferences, people, plans).",
    {"fact": {"type": "string", "description": "The fact, written as one short sentence."}},
    ["fact"],
)
def remember(fact: str):
    config.NOTES_FILE.parent.mkdir(exist_ok=True)
    stamp = datetime.now().strftime("%Y-%m-%d")
    with open(config.NOTES_FILE, "a", encoding="utf-8") as f:
        f.write(f"- [{stamp}] {fact.strip()}\n")
    return "Saved."


@tool(
    "open_website",
    "Open a website in Google Chrome.",
    {"url": {"type": "string", "description": "Full URL, e.g. https://www.youtube.com"}},
    ["url"],
)
def open_website(url: str):
    import os, subprocess
    if not url.startswith(("http://", "https://")):
        url = "https://" + url
    chrome = r"C:\Program Files\Google\Chrome\Application\chrome.exe"
    if os.path.exists(chrome):
        subprocess.Popen([chrome, url])
        return f"Opened {url} in Chrome."
    webbrowser.open(url)
    return f"Chrome not found, opened {url} in the default browser instead."
