"""Push a short message to Agastya's phone through the Telegram bot (no extra packages, ~0.3 s, off the
voice path). Needs TELEGRAM_BOT_TOKEN and TELEGRAM_CHAT_ID in .env; does nothing if either is missing."""
import json
import os
import urllib.parse
import urllib.request

TIMEOUT = 5


def telegram(text: str) -> bool:
    """Send `text` to the owner's chat. True if Telegram accepted it, False if not configured."""
    token = os.getenv("TELEGRAM_BOT_TOKEN")
    chat = os.getenv("TELEGRAM_CHAT_ID")
    if not token or not chat:
        return False
    body = urllib.parse.urlencode({"chat_id": chat, "text": text}).encode()
    req = urllib.request.Request(f"https://api.telegram.org/bot{token}/sendMessage", data=body)
    with urllib.request.urlopen(req, timeout=TIMEOUT) as r:          # errors don't include the token
        return bool(json.loads(r.read()).get("ok"))
