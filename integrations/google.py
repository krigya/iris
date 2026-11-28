"""Gmail + Google Calendar, read-only.
One-time setup: put credentials.json (from Google Cloud) in the iris folder, then run
    python -m integrations.google
and sign in. The login is saved to memory/google_token.json (never committed)."""
import base64
import re
from datetime import datetime

import config

SCOPES = ["https://www.googleapis.com/auth/gmail.readonly",
          "https://www.googleapis.com/auth/calendar.readonly"]
CREDENTIALS = config.ROOT / "credentials.json"
TOKEN = config.MEMORY_DIR / "google_token.json"
_services = {}


def connected() -> bool:
    return TOKEN.exists()


def _creds(interactive: bool = False):
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    creds = Credentials.from_authorized_user_file(str(TOKEN), SCOPES) if TOKEN.exists() else None
    if creds and creds.expired and creds.refresh_token:
        creds.refresh(Request())
        TOKEN.write_text(creds.to_json())
    if not creds or not creds.valid:
        if not interactive:
            raise RuntimeError("Google not connected - run: python -m integrations.google")
        from google_auth_oauthlib.flow import InstalledAppFlow
        creds = InstalledAppFlow.from_client_secrets_file(str(CREDENTIALS), SCOPES).run_local_server(port=0)
        TOKEN.write_text(creds.to_json())
    return creds


def _svc(name: str, version: str):
    if name not in _services:
        from googleapiclient.discovery import build
        _services[name] = build(name, version, credentials=_creds(), cache_discovery=False)
    return _services[name]


# ---------- Gmail ----------
def search_mail(query: str, max_results: int = 5) -> list[dict]:
    gm = _svc("gmail", "v1")
    ids = gm.users().messages().list(userId="me", q=query, maxResults=max_results).execute().get("messages", [])
    out = []
    for m in ids:
        msg = gm.users().messages().get(userId="me", id=m["id"], format="metadata",
                                        metadataHeaders=["From", "Subject", "Date"]).execute()
        h = {x["name"]: x["value"] for x in msg["payload"]["headers"]}
        out.append({"id": m["id"], "from": h.get("From", ""), "subject": h.get("Subject", ""),
                    "date": h.get("Date", ""), "preview": msg.get("snippet", ""),
                    "unread": "UNREAD" in msg.get("labelIds", [])})
    return out


def _body(payload) -> str:
    if payload.get("mimeType") == "text/plain" and payload.get("body", {}).get("data"):
        return base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "ignore")
    for part in payload.get("parts", []) or []:
        text = _body(part)
        if text:
            return text
    if payload.get("mimeType") == "text/html" and payload.get("body", {}).get("data"):
        html = base64.urlsafe_b64decode(payload["body"]["data"]).decode("utf-8", "ignore")
        return re.sub(r"<[^>]+>", " ", html)
    return ""


def read_mail(message_id: str, max_chars: int = 3000) -> str:
    msg = _svc("gmail", "v1").users().messages().get(userId="me", id=message_id, format="full").execute()
    h = {x["name"]: x["value"] for x in msg["payload"]["headers"]}
    body = re.sub(r"\s+", " ", _body(msg["payload"])).strip()
    return f"From: {h.get('From')}\nSubject: {h.get('Subject')}\nDate: {h.get('Date')}\n\n{body[:max_chars]}"


# ---------- Calendar ----------
def calendar_events(start: datetime, end: datetime) -> list[dict]:
    cal = _svc("calendar", "v3")
    tz = datetime.now().astimezone().tzinfo
    items = cal.events().list(calendarId="primary", timeMin=start.replace(tzinfo=tz).isoformat(),
                              timeMax=end.replace(tzinfo=tz).isoformat(), singleEvents=True,
                              orderBy="startTime", maxResults=50).execute().get("items", [])
    out = []
    for it in items:
        s, e = it["start"], it["end"]
        all_day = "date" in s
        parse = (lambda d: datetime.fromisoformat(d["date"])) if all_day else \
                (lambda d: datetime.fromisoformat(d["dateTime"]).astimezone().replace(tzinfo=None))
        out.append({"source": "Google Calendar", "title": it.get("summary", "(no title)"),
                    "start": parse(s), "end": parse(e), "all_day": all_day,
                    "location": it.get("location", "")})
    return out


if __name__ == "__main__":
    if not CREDENTIALS.exists():
        print(f"Put credentials.json in {config.ROOT} first (see the setup steps).")
    else:
        _creds(interactive=True)
        print("Google connected. Latest email:", search_mail("in:inbox", 1)[:1])
