"""Turn written text into something that sounds right when spoken.
The brain is told to write for speech in voice mode; this catches whatever slips through."""
import re

from num2words import num2words

_SYMBOLS = {
    "γ": " gamma ", "π": " pi ", "θ": " theta ", "λ": " lambda ", "μ": " mu ", "σ": " sigma ",
    "Δ": " delta ", "δ": " delta ", "α": " alpha ", "β": " beta ", "ω": " omega ", "ε": " epsilon ",
    "∑": " the sum of ", "∫": " the integral of ", "√": " the square root of ", "∞": " infinity ",
    "≈": " approximately ", "≠": " is not equal to ", "≤": " is at most ", "≥": " is at least ",
    "→": " tends to ", "×": " times ", "÷": " divided by ", "±": " plus or minus ", "°": " degrees",
    "−": " minus ", "=": " equals ", "+": " plus ", "^": " to the power of ", "%": " percent",
    "~": " about ", "&": " and ", "²": " squared", "³": " cubed", "ⁿ": " to the n",
}
_SUBSCRIPTS = str.maketrans("₀₁₂₃₄₅₆₇₈₉ₙᵢⱼₖ", "0123456789nijk")
_WORDS = [
    (r"\be\.g\.", "for example"), (r"\bi\.e\.", "that is"), (r"\betc\.", "et cetera"),
    (r"\bvs\.?", "versus"), (r"\blim\b", "the limit"), (r"\bln\b", "the natural log of"),
    (r"\bsin\b", "sine"), (r"\bcos\b", "cos"), (r"\btan\b", "tan"),
]


_AMPM = r"(?:\s*([ap])\.?\s?m\.?\b)"
_TIME_COLON = re.compile(r"\b([01]?\d|2[0-3]):([0-5]\d)" + _AMPM + "?", re.IGNORECASE)
_TIME_DOT = re.compile(r"\b(1[0-2]|0?[1-9])\.([0-5]\d)" + _AMPM, re.IGNORECASE)      # 1.30pm (needs am/pm)
_TIME_RANGE = re.compile(r"(\b\d{1,2}[:.]\d{2}(?:\s*[ap]\.?\s?m\.?)?)\s*[-\u2013\u2014]\s*(?=\d{1,2}[:.]\d{2})",
                         re.IGNORECASE)


def _time(m):
    """13:00 -> one P M, 9:30 am -> nine thirty A M, 14:05 -> two oh five P M"""
    h, mins, ap = int(m.group(1)), int(m.group(2)), (m.group(3) or "").lower()
    if not ap:
        ap = "p" if h >= 12 else "a"
    if h > 12:
        h -= 12
    h = h or 12
    spoken = num2words(h)
    if mins:
        spoken += f" oh {num2words(mins)}" if mins < 10 else f" {num2words(mins)}"
    return f"{spoken} {ap.upper()} M"


def _decimal(m):
    whole, frac = m.group(1).replace(",", ""), m.group(2)
    return f"{num2words(int(whole))} point {' '.join(num2words(int(d)) for d in frac)}"


def speakable(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[*_`#>\[\]{}|]", "", text)                    # markdown
    text = re.sub(r"(\w)([₀-₉ₙᵢⱼₖ]+)", lambda m: f"{m.group(1)} {m.group(2).translate(_SUBSCRIPTS)}", text)
    text = _TIME_RANGE.sub(r"\1 to ", text)                         # 13:00-14:00 -> 13:00 to 14:00
    text = _TIME_COLON.sub(_time, text)                             # times before decimals,
    text = _TIME_DOT.sub(_time, text)                               # so 1.00pm isn't "one point zero zero"
    text = re.sub(r"\b(\d{1,2})\s?([ap])\.?m\.?\b", lambda m: f"{num2words(int(m.group(1)))} {m.group(2).upper()} M",
                  text, flags=re.IGNORECASE)                       # 1pm -> one P M
    text = re.sub(r"(?<![\d/])(\d)\s*/\s*([a-z\d])(?![\d/])", r"\1 over \2", text)   # 1/2 -> 1 over 2 (not dates)
    text = re.sub(r"(\d[\d,]*)\.(\d+)", _decimal, text)            # 0.5772 -> zero point five seven...
    for pattern, word in _WORDS:
        text = re.sub(pattern, word, text, flags=re.IGNORECASE)
    for sym, word in _SYMBOLS.items():
        text = text.replace(sym, word)
    text = text.replace("(", ", ").replace(")", ", ")
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    text = re.sub(r",\s*,", ",", text)
    return re.sub(r"\s+", " ", text).strip(" ,")
