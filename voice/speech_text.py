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


def _decimal(m):
    whole, frac = m.group(1).replace(",", ""), m.group(2)
    return f"{num2words(int(whole))} point {' '.join(num2words(int(d)) for d in frac)}"


def speakable(text: str) -> str:
    text = re.sub(r"<think>.*?</think>", "", text, flags=re.DOTALL)
    text = re.sub(r"https?://\S+", "a link", text)
    text = re.sub(r"[*_`#>\[\]{}|]", "", text)                    # markdown
    text = re.sub(r"(\w)([₀-₉ₙᵢⱼₖ]+)", lambda m: f"{m.group(1)} {m.group(2).translate(_SUBSCRIPTS)}", text)
    text = re.sub(r"(\d)\s*/\s*([a-z\d])", r"\1 over \2", text)    # 1/2, 1/n -> 1 over 2
    text = re.sub(r"(\d[\d,]*)\.(\d+)", _decimal, text)            # 0.5772 -> zero point five seven...
    for pattern, word in _WORDS:
        text = re.sub(pattern, word, text, flags=re.IGNORECASE)
    for sym, word in _SYMBOLS.items():
        text = text.replace(sym, word)
    text = text.replace("(", ", ").replace(")", ", ")
    text = re.sub(r"\s+([,.!?])", r"\1", text)
    text = re.sub(r",\s*,", ",", text)
    return re.sub(r"\s+", " ", text).strip(" ,")
