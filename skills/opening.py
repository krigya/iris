"""'Open YouTube', 'open Discord and Spotify', 'google honey bun recipes': done by code when it's clear what he means.
Anything it isn't sure about is left to the brain."""
import re
import urllib.parse

from . import skill

SITES = {"youtube": "https://www.youtube.com", "google": "https://www.google.com", "github": "https://github.com",
         "moodle": "https://moodle.ucl.ac.uk", "ucl moodle": "https://moodle.ucl.ac.uk", "gmail": "https://mail.google.com",
         "my email": "https://mail.google.com", "outlook": "https://outlook.office.com", "ucl email": "https://outlook.office.com",
         "whatsapp web": "https://web.whatsapp.com", "chatgpt": "https://chatgpt.com", "claude": "https://claude.ai",
         "netflix": "https://www.netflix.com", "reddit": "https://www.reddit.com", "twitch": "https://www.twitch.tv",
         "spotify": "https://open.spotify.com", "overleaf": "https://www.overleaf.com", "arxiv": "https://arxiv.org",
         "wikipedia": "https://www.wikipedia.org", "linkedin": "https://www.linkedin.com", "instagram": "https://www.instagram.com",
         "google drive": "https://drive.google.com", "google docs": "https://docs.google.com", "amazon": "https://www.amazon.co.uk",
         "desmos": "https://www.desmos.com/calculator", "wolfram alpha": "https://www.wolframalpha.com"}


def _app(name: str) -> tuple[float, str]:
    """(how sure, its real name). Only names that clearly match count."""
    from tools import apps
    apps._ready.wait(timeout=3)
    best = apps.best_matches(name, 1)
    if not best:
        return 0, ""
    score, real = best[0]
    n, r = apps._norm(apps.ALIASES.get(name, name)), apps._norm(real)
    return (1, real) if score == 1 else (.9, real) if len(n) >= 4 and r.startswith(n) else (0, "")


def find(name: str, browser: bool = False):
    """('site', url) or ('app', name), or None if it isn't clear."""
    name = re.sub(r"^(?:the|my|up) (?!email)|\s+(?:app|website|site|page)$", "", name.strip(" ,.")).strip()
    sure, real = _app(name)
    if sure == 1 and not browser:
        return "app", real
    if name in SITES:
        return "site", SITES[name]
    if re.fullmatch(r"(?:www\.)?[a-z0-9-]+\.(?:com|org|net|co\.uk|ac\.uk|io|ai|dev|gg)", name):
        return "site", "https://" + name
    return ("app", real) if sure and not browser else None


@skill(r"(?:open|launch|load|pull|bring|fire|boot|start)(?: me)?(?: up)? (?P<what>.{2,60}?)(?: up)?(?P<web>,? (?:on|in|using) (?:google chrome|chrome|google|my browser|the browser))?")
def open_things(m, remote):
    from tools import apps, basic
    found = [find(x, bool(m["web"])) for x in re.split(r",? and |, ?", m["what"]) if x.strip()]
    if not found or None in found or len(found) > 5:
        return None
    done, failed = [], []
    for kind, target in dict.fromkeys(found):
        result = basic.open_website(target) if kind == "site" else apps.open_app(target)
        name = next((n for n, u in SITES.items() if u == target), target.removeprefix("https://")) if kind == "site" else target
        name = {"github": "GitHub", "youtube": "YouTube", "ucl moodle": "Moodle", "arxiv": "arXiv", "chatgpt": "ChatGPT"}.get(name, name)
        (done if result.startswith("Opened") else failed).append(name[0].upper() + name[1:])
    said = f"Opening {' and '.join(done)}." if done else ""
    return " ".join(x for x in (said, f"I couldn't open {' or '.join(failed)}." if failed else "") if x)


@skill(r"(?:just )?(?:search|look)(?: it| this| that)? up on google[:,]? (?P<q1>.+)|google (?P<q2>(?!chrome|drive|docs|maps|calendar).+)|"
       r"(?:search|look)(?: up)?(?: for)? (?P<q3>.+?)(?: up)? on (?:google|the web|the internet)|"
       r"search (?:google|the web|the internet|online)(?: for)? (?P<q4>.+)")
def google(m, remote):
    from tools import basic
    from . import original
    q = next(g for g in m.groups() if g)
    if q in ("it", "this", "that", "up", "it up"):
        return None                                           # he means something said earlier
    basic.open_website("https://www.google.com/search?q=" + urllib.parse.quote_plus(original(q)))
    return f"Searching Google for {original(q)}."
