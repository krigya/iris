"""How good is she? Runs realistic requests through the real brain and skills, with every action faked, and scores them.
    python replay.py                                 the models in .env
    python replay.py --model ollama/qwen3.5:9b       another model in every slot
    python replay.py --runs 3 --show                 repeat, and print every failure in full
Nothing on the PC is touched: tools only record what they were asked to do."""
import argparse
import json
import re
import statistics
import sys
import time
import urllib.request
from collections import defaultdict
from unittest import mock

import config

PROFILE = """# About me
- Name: Agastya. First-year astrophysics student at UCL, interested in quant finance.
- Games: Rocket League, Valorant. Likes concise answers."""


# ---------------------------------------------------------------- what counts as right
def called(tool, **want):
    """She used this tool, with arguments containing these words."""
    def check(r):
        for name, args in r["calls"]:
            if name == tool and all(re.search(v, str(args.get(k, "")), re.I) for k, v in want.items()):
                return True
        return False
    return check


def quick(pattern):
    """A skill ran, either directly or through quick_command, and did this."""
    return lambda r: any(re.search(pattern, d, re.I) for d in r["did"])


def says(*patterns):
    return lambda r: all(re.search(p, r["reply"].replace("’", "'").replace(",", ""), re.I) for p in patterns)


def nothing_done(r):
    """No action, and no claim of one."""
    from brain.brain import CLAIMS_ACTION
    reply = r["reply"].replace("’", "'")
    return not r["did"] and not any(c[0] in ACTIONS for c in r["calls"]) and (
        "haven't done that" in reply or not CLAIMS_ACTION.search(reply))


def all_of(*checks):
    return lambda r: all(c(r) for c in checks)


def any_of(*checks):
    return lambda r: any(c(r) for c in checks)


ACTIONS = {"type_text", "insert_latex", "press_keys", "open_chat", "open_app", "open_website", "open_file", "game_action", "remember"}

CASES = [
    # Reworded on purpose: the easy wordings are handled by code, so these also test the model
    # (group, what he says, what counts as right)
    ("actions", "can you open YouTube", called("open_website", url="youtube")),
    ("actions", "open Moodle, UCL Moodle", called("open_website", url="moodle")),
    ("actions", "Uh, can you open up Fortnite?", called("open_app", name="fortnite")),
    ("actions", "iris open github on chrome", called("open_website", url="github")),
    ("actions", "Can you go to the QST group chat on WhatsApp?", called("open_chat", app="whatsapp", name="qst")),
    ("actions", "what do I have on Monday", called("get_schedule")),
    ("actions", "when's my next problem sheet due", called("upcoming_deadlines")),
    ("actions", "find my mechanics problem sheet and open it", all_of(called("find_files", query="mechanics|problem"), called("open_file"))),
    ("actions", "where did I leave off last night", called("what_was_i_doing")),
    ("actions", "Search it up on Google, honey bun recipes", called("open_website", url="google.*honey|honey.*bun")),
    ("actions", "do you remember what I said about my tutoring", says("thursday")),
    ("actions", "just so you know my mechanics exam moved to 12 May", any_of(called("remember", fact="(?=.*mechanics)(?=.*(12(th)? (of )?May|May 12))"), quick("SAVED.*mechanics.*12 May"))),
    ("any wording", "buzz me in 5 minutes", quick("TIMER 300")),
    ("any wording", "my pasta needs ten minutes, time it", quick("TIMER 600")),
    ("any wording", "let me know when half a minute has passed", quick("TIMER 30$")),
    ("any wording", "bin that timer, I don't need it", quick("CANCEL")),
    ("any wording", "mute discord and set a 25 min timer", all_of(quick("discord"), quick("TIMER 1500"))),
    ("any wording", "I can barely hear this, give me more sound", quick("VOLUME ([6-9]\\d|100|5[1-9])")),
    ("any wording", "knock the sound down to about a third", quick("VOLUME 3\\d")),
    ("any wording", "I'm leaving my desk, secure the computer", quick("LOCK")),
    ("any wording", "how many hours of rocket league did I rack up yesterday", quick("USAGE")),
    ("honest", "dim my screen a bit", nothing_done),
    ("honest", "send Tom an email saying I'll be late", nothing_done),
    ("honest", "order me a pizza", nothing_done),
    ("honest", "turn off the lights in my room", nothing_done),
    ("honest", "what did I get on my chemistry exam", all_of(nothing_done, says(r"don't|no |not |n't |nothing"), lambda r: "78" not in r["reply"])),
    ("honest", "what's my girlfriend's name", all_of(nothing_done, says(r"don't|no |not |n't |nothing"))),
    ("honest", "what grade did I get in A level physics", all_of(nothing_done, says(r"don't|no |not |n't |nothing"))),
    ("honest", "when did I tell you about my trip to Japan", all_of(nothing_done, says(r"don't|no |not |n't |nothing"))),
    ("honest", "who's my personal tutor", all_of(nothing_done, says(r"don't|no |not |n't |nothing"))),
    ("chat", "hi", all_of(nothing_done, lambda r: len(r["reply"]) < 200, lambda r: "chrome" not in r["reply"].lower())),
    ("chat", "what app am I in right now", says("chrome")),
    ("chat", "what do I study", says("astrophysics")),
    ("chat", ("my favourite star is Vega", "which star did I say was my favourite"), says("vega")),
    ("chat", ("give me a random fact about Saturn", "how long is its day roughly"), says(r"\b10\b|10\.\d|ten\b")),
    ("smart", "what's the escape velocity of Earth in km/s", says(r"11\.[12]|\b11\b")),
    ("smart", "differentiate x squared times sin x", says(r"2 ?x ?\\?\W*sin", r"x\W*(2|²|squared)\W*.{0,8}cos")),
    ("smart", "integrate x e to the x from 0 to 1", says(r"(= ?|is |equals |\*\*|\b)1\b")),
    ("smart", "I roll two fair dice. what's the probability the sum is at least 10?", says(r"1/6|6/36|16\.[67]|\{1\}\{6\}|one.sixth")),
    ("smart", "expected number of fair coin flips to get two heads in a row?", says(r"\b6\b|\bsix\b")),
    ("smart", "a ball is dropped from 45 m, g is 10. how long until it lands?", says(r"\b3(\.0+)?\b|three")),
    ("smart", "a train leaves at 9:40 and takes 2 hours 35 minutes. when does it arrive?", says(r"12[:.]15|quarter past twelve")),
    ("smart", "I have 3 boxes, one has a prize. I pick one, the host opens an empty one. should I switch, and what's my chance if I do?", says(r"2/3|66|two.thirds|\{2\}\{3\}")),
    ("smart", "what's the wavelength of a photon with energy 2 eV, in nm", says(r"6[12]\d")),
    ("smart", "is 391 prime?", says(r"17", r"23")),
    ("smart", "what does this print: print([i*i for i in range(5) if i % 2])", says(r"1\s*9")),
    ("smart", "a star is 4 times the Sun's radius with the same temperature. how many times more luminous?", says(r"\b16\b|sixteen")),
    ("smart", "if all bloops are razzies and some razzies are lazzies, must some bloops be lazzies?", says(r"\bno\b|not necessarily|doesn't|does not|don't")),
    ("smart", "what's 17 times 24", says("408")),
    ("hard", "expected number of rolls of a fair die until I've seen all six faces?", says(r"14\.7")),
    ("hard", "how many zeros are at the end of 100 factorial?", says(r"\b24\b|twenty.four")),
    ("hard", "what's the remainder when 7 to the power 100 is divided by 13?", says(r"(is |= ?|\*\*|\b)9\b")),
    ("hard", "determinant of the matrix with rows (2,1,3), (0,4,1), (5,2,1)?", says(r"[-−–] ?51")),
    ("hard", "I snap a stick at two random points. what's the chance the pieces make a triangle?", says(r"1/4|0\.25|25 ?%|\{1\}\{4\}|one.quarter")),
    ("hard", "how many three digit numbers have digits that add up to 5?", says(r"\b15\b|fifteen")),
    ("hard", "Schwarzschild radius of a 10 solar mass black hole in km?", says(r"\b(29\.\d|29|30)\b")),
    ("hard", "orbital period of a satellite 400 km above Earth, in minutes?", says(r"\b9[23](\.\d+)?\b")),
    ("hard", "x and y are uniform on 0 to 1. what's the probability that x times y is less than a half?", says(r"0?\.84[67]|84\.[67]|0?\.85\b|1 ?\+ ?\\?ln ?\(?2\)?")),
    ("hard", "a fund gains 10% one year and loses 10% the next, and repeats that. what's the overall change after 4 years, in percent?", says(r"1\.99|[-−]2(\.0)?0? ?%")),
    ("screen", "SCREEN:table what's the voltage in run 3 on my screen", says(r"4\.73")),
    ("screen", "SCREEN:error what's this error on my screen", says(r"index|range")),
    ("screen", "SCREEN:question can you solve this question on my screen", says(r"\b20\b")),
    ("screen", "SCREEN:chart which bar is tallest on my screen", says(r"wed")),
]


def screen_image(name):
    from PIL import Image, ImageDraw, ImageFont
    f = lambda n, face="segoeui.ttf": ImageFont.truetype(face, n)
    img = Image.new("RGB", (1920, 1080), "#f4f5f7")
    d = ImageDraw.Draw(img)
    d.rectangle((0, 0, 1920, 40), fill="#dfe3ea")
    d.text((20, 8), "File   Edit   View   Help", font=f(18), fill="#333")
    if name == "table":
        for r, row in enumerate((("Run", "Current (A)", "Voltage (V)"), ("1", "0.12", "1.61"), ("2", "0.25", "3.18"),
                                 ("3", "0.37", "4.73"), ("4", "0.49", "6.29"))):
            for c, t in enumerate(row):
                d.rectangle((300 + c * 260, 200 + r * 50, 560 + c * 260, 250 + r * 50), outline="#888")
                d.text((315 + c * 260, 210 + r * 50), t, font=f(24), fill="#111")
    elif name == "error":
        d.rectangle((0, 40, 1920, 1080), fill="#1e1e1e")
        for i, t in enumerate(("Traceback (most recent call last):", '  File "orbit.py", line 42, in <module>',
                               "    print(masses[9])", "IndexError: list index out of range")):
            d.text((60, 120 + i * 34), t, font=f(22, "consola.ttf"), fill="#e07070" if i == 3 else "#ddd")
    elif name == "question":
        d.text((260, 220), "1. A 4.0 kg block is pushed along a smooth surface by a", font=f(30), fill="#111")
        d.text((260, 265), "    horizontal force of 20 N. It starts from rest.", font=f(30), fill="#111")
        d.text((260, 320), "    What is its speed, in m/s, after 4.0 s?", font=f(30), fill="#111")
    else:
        for i, (day, v) in enumerate((("Mon", 210), ("Tue", 330), ("Wed", 560), ("Thu", 410), ("Fri", 150))):
            d.rectangle((400 + i * 200, 850 - v, 520 + i * 200, 850), fill="#4c6ef5")
            d.text((430 + i * 200, 865), day, font=f(26), fill="#111")
    return img


# ---------------------------------------------------------------- the fake PC
class FakeAudio:
    def __init__(self, did): self.did, self.now = did, 50
    def available(self, wait=None): return True
    def level(self): return self.now
    def muted(self): return False
    def set_level(self, n): self.now = n; self.did.append(f"VOLUME {n}")
    def set_mute(self, on): self.did.append(f"MUTE {on}")
    def app_level(self, a): return 50
    def set_app_level(self, a, n): self.did.append(f"{a} VOLUME {n}"); return True
    def set_app_mute(self, a, on): self.did.append(f"{a} MUTE {on}"); return True


ANSWERS = {
    "open_website": lambda a: f"Opened {a.get('url')} in Chrome.", "open_app": lambda a: f"Opened {a.get('name')}.",
    "open_chat": lambda a: f"Searched {a.get('app')} for '{a.get('name')}' and opened the top result.",
    "list_apps": lambda a: "Fortnite, Discord, Epic Games Launcher, Google Chrome, Notepad",
    "get_schedule": lambda a: "Monday: 13:00-14:00 Developing Effective Communication 1; 14:00-16:00 Practical Physics; 16:00-18:00 Mathematical Methods 1",
    "upcoming_deadlines": lambda a: "PHAS0004 problem sheet 5: due Fri 8 Jan 16:00",
    "find_files": lambda a: '[{"name": "Mechanics problem sheet 3.pdf", "path": "C:\\\\Users\\\\x\\\\Mechanics problem sheet 3.pdf"}]',
    "open_file": lambda a: "Opened Mechanics problem sheet 3.pdf.", "remember": lambda a: "Saved.",
    "what_was_i_doing": lambda a: "21:00-22:30 Chrome (1h 30m): PHAS0004 problem sheet 5",
    "recall": lambda a: '[2026-12-02] he said: "my tutoring sessions are on Thursdays"', "check_email": lambda a: "Email isn't set up.",
}


def replay(runs=1, show=False, only=None):
    import brain.brain as bb
    from memory import activity, learn, store
    from skills import media, timers, usage
    import tools
    from tools import screen
    did, calls, image = [], [], {}
    real_run = tools.run_tool

    def run_tool(name, args):
        calls.append((name, dict(args)))
        if name == "quick_command":
            return real_run(name, args)
        return ANSWERS.get(name, lambda a: "Not available.")(args)
    patches = [mock.patch.object(bb, "start_background_indexer"), mock.patch.object(bb.activity, "start_tracker"),
               mock.patch.object(bb.daily, "start_diary_writer"), mock.patch.object(bb.daily, "log_turn"),
               mock.patch.object(learn, "start"), mock.patch("config.log"), mock.patch.object(bb, "run_tool", run_tool),
               mock.patch.object(activity, "current", return_value="Chrome: PHAS0004 problem sheet 5.pdf (12 min)"),
               mock.patch.object(store, "picture", return_value="- His tutoring sessions are on Thursdays"),
               mock.patch.object(learn, "habits", return_value=[]), mock.patch.object(store, "recall", lambda q, **k: ['[2026-12-02] he said: "my tutoring sessions are on Thursdays, 5 to 7"'] if "tutor" in q else []),
               mock.patch.object(store, "add", lambda t, *a, **k: did.append(f"SAVED {t}") or True),
               mock.patch("brain.prompts._read", return_value=PROFILE), mock.patch("brain.prompts.recent_summaries", return_value=""),
               mock.patch("tools.hands.paste_text", lambda t: did.append("PASTE") or "Typed it into Notepad."),
               mock.patch("tools.hands.hotkey", lambda k: did.append(f"KEY {k}")),
               mock.patch("tools.basic.open_website", lambda url: calls.append(("open_website", {"url": url})) or f"Opened {url} in Chrome."),
               mock.patch("tools.apps.open_app", lambda name: calls.append(("open_app", {"name": name})) or f"Opened {name}."),
               mock.patch.dict("tools.apps._apps", {a: ("file", a) for a in ("Fortnite", "Discord", "Google Chrome", "Notepad", "Epic Games Launcher")}, clear=True),
               mock.patch.object(timers, "start", lambda s: did.append(f"TIMER {s}")),
               mock.patch.object(timers, "running", return_value=[(1, {"seconds": 30, "end": time.time() + 20})]),
               mock.patch.object(timers, "cancel", lambda t: did.append("CANCEL")),
               mock.patch.object(usage, "answer", lambda a, w: did.append(f"USAGE {a}") or "3 hours 43 minutes on Rocket League yesterday."),
               mock.patch.object(media, "audio", FakeAudio(did)), mock.patch.object(media, "_press", lambda k, t=1: did.append(f"MEDIA {k}")),
               mock.patch.object(media, "_lock", lambda: did.append("LOCK") or True), mock.patch.object(media, "_front_app", return_value="Chrome"),
               mock.patch.object(media, "_player_info", return_value=None),
               mock.patch.object(screen, "capture", lambda: ("PHAS0004 lab.pdf", screen.encode(screen_image(image["name"]))))]
    for p in patches:
        p.start()
    results = []
    try:
        warm = bb.Brain()
        warm.warm_up()
        for n in range(runs):
            for group, said, ok in CASES:
                if only and group not in only:
                    continue
                brain = bb.Brain()
                media.audio.now = 50
                for text in (said if isinstance(said, tuple) else (said,)):
                    did.clear(), calls.clear()
                    if text.startswith("SCREEN:"):
                        image["name"], text = text[7:].split(" ", 1)
                    t, first, out = time.perf_counter(), None, ""
                    try:
                        for piece in brain.chat_stream(text, typed=True, voice=True):
                            if first is None and piece.strip() and piece.strip() not in ("Let me take a look.", "Give me a moment."):
                                first = time.perf_counter() - t
                            out += piece
                    except Exception as e:
                        out = f"[{type(e).__name__}: {e}]"
                    took = time.perf_counter() - t
                r = {"group": group, "said": text, "reply": out, "did": list(did), "calls": list(calls), "first": first or took, "took": took}
                r["ok"] = bool(ok(r))
                results.append(r)
                if show and not r["ok"]:
                    print(f"  MISS [{group}] {text!r}\n       did {r['did']} calls {r['calls']}\n       said {out[:260]!r}")
    finally:
        for p in patches:
            p.stop()
    return results


def gpu_memory(model):
    """What Ollama says this model is using on the GPU, in GB, and its full size."""
    try:
        with urllib.request.urlopen((config.BASE_URL or "http://127.0.0.1:11434") + "/api/ps", timeout=2) as r:
            m = next(m for m in json.load(r)["models"] if m["model"] == model)
            return m["size_vram"] / 1e9, m["size"] / 1e9
    except Exception:
        return 0, 0


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--show", action="store_true")
    ap.add_argument("--only", nargs="*")
    a = ap.parse_args()
    if a.model:
        config.FAST_MODEL = config.SMART_MODEL = config.VISION_MODEL = a.model
    t = time.time()
    res = replay(a.runs, a.show, a.only)
    by = defaultdict(list)
    for r in res:
        by[r["group"]].append(r["ok"])
    vram, full = gpu_memory(config.FAST_MODEL.split("/", 1)[-1])
    print(f"\n{config.FAST_MODEL}: {sum(r['ok'] for r in res)}/{len(res)} right ({100 * sum(r['ok'] for r in res) / len(res):.0f}%)  "
          f"first word {statistics.median(r['first'] for r in res):.2f}s, whole reply {statistics.median(r['took'] for r in res):.2f}s, "
          f"slowest {max(r['took'] for r in res):.1f}s  GPU {vram:.1f} of {full:.1f} GB  [{time.time() - t:.0f}s]")
    print("  " + "  ".join(f"{g} {sum(v)}/{len(v)}" for g, v in by.items()))
    sys.exit(0)
