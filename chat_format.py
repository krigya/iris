"""Turns a reply into styled pieces for the chat window: simple markdown, code blocks, and LaTeX as plain
Unicode maths (x², ∫, √). No Tk in here, so it's easy to test."""
import re

_SYMBOLS = {
    "alpha": "α", "beta": "β", "gamma": "γ", "delta": "δ", "epsilon": "ε", "varepsilon": "ε", "zeta": "ζ",
    "eta": "η", "theta": "θ", "iota": "ι", "kappa": "κ", "lambda": "λ", "mu": "μ", "nu": "ν", "xi": "ξ", "pi": "π",
    "rho": "ρ", "sigma": "σ", "tau": "τ", "phi": "φ", "varphi": "φ", "chi": "χ", "psi": "ψ", "omega": "ω",
    "Gamma": "Γ", "Delta": "Δ", "Theta": "Θ", "Lambda": "Λ", "Xi": "Ξ", "Pi": "Π", "Sigma": "Σ", "Phi": "Φ",
    "Psi": "Ψ", "Omega": "Ω", "int": "∫", "iint": "∬", "oint": "∮", "sum": "∑", "prod": "∏", "infty": "∞",
    "partial": "∂", "nabla": "∇", "times": "×", "cdot": "·", "div": "÷", "pm": "±", "mp": "∓", "leq": "≤", "le": "≤",
    "geq": "≥", "ge": "≥", "neq": "≠", "ne": "≠", "approx": "≈", "equiv": "≡", "sim": "∼", "propto": "∝", "to": "→",
    "rightarrow": "→", "Rightarrow": "⇒", "leftarrow": "←", "iff": "⇔", "in": "∈", "forall": "∀", "exists": "∃",
    "hbar": "ħ", "ell": "ℓ", "odot": "⊙", "oplus": "⊕", "circ": "°", "langle": "⟨", "rangle": "⟩", "ldots": "…",
    "cdots": "⋯", "dots": "…", "quad": "  ", "qquad": "    ", "degree": "°", "angle": "∠", "perp": "⊥", "dagger": "†",
}
_UP = dict(zip("0123456789+-=()abcdefghijklmnoprstuvwxyzT*", "⁰¹²³⁴⁵⁶⁷⁸⁹⁺⁻⁼⁽⁾ᵃᵇᶜᵈᵉᶠᵍʰⁱʲᵏˡᵐⁿᵒᵖʳˢᵗᵘᵛʷˣʸᶻᵀ*"))
_DOWN = dict(zip("0123456789+-=()aehijklmnoprstuvx", "₀₁₂₃₄₅₆₇₈₉₊₋₌₍₎ₐₑₕᵢⱼₖₗₘₙₒₚᵣₛₜᵤᵥₓ"))


def _script(body: str, table: dict, mark: str) -> str:
    body = body.strip()
    if body and all(c in table for c in body):
        return "".join(table[c] for c in body)
    return mark + (body if len(body) == 1 else f"({body})")


def _group(s: str) -> str:
    """Brackets only where they're needed: 2m stays, a+b becomes (a+b)."""
    s = s.strip()
    return f"({s})" if re.search(r"[\s+\-/=·×]", s) and len(s) > 1 else s


def maths(tex: str) -> str:
    """'\\frac{\\hbar^2}{2m}' -> 'ħ²/(2m)'. Anything it doesn't know is left readable."""
    s = re.sub(r"\\(?:left|right|displaystyle|limits|,|;|!|:)", lambda m: " " if m[0] in ("\\,", "\\;", "\\:") else "", tex)
    s = re.sub(r"\\(?:text|mathrm|mathbf|mathcal|operatorname|vec|hat|bar)\s*\{([^{}]*)\}", r"\1", s)
    s = re.sub(r"\\([A-Za-z]+)( (?=\w))?", lambda m: _SYMBOLS.get(m[1], m[0]) +
               (m[2] if m[2] and not _SYMBOLS.get(m[1], "?").isalpha() else ""), s)
    for _ in range(8):                               # innermost braces first
        before = s
        s = re.sub(r"\\sqrt\s*\{([^{}]*)\}", lambda m: "√" + _group(m[1]), s)
        s = re.sub(r"\^\s*\{([^{}]*)\}", lambda m: _script(m[1], _UP, "^"), s)
        s = re.sub(r"_\s*\{([^{}]*)\}", lambda m: _script(m[1], _DOWN, "_"), s)
        s = re.sub(r"\\[dt]?frac\s*\{([^{}]*)\}\s*\{([^{}]*)\}",
                   lambda m: f"{_group(m[1])}/{m[2].strip() if len(m[2].strip()) == 1 else '(' + m[2].strip() + ')'}", s)
        if s == before:
            break
    s = re.sub(r"\^(\w|[+\-*])", lambda m: _script(m[1], _UP, "^"), s)
    s = re.sub(r"_(\w)", lambda m: _script(m[1], _DOWN, "_"), s)
    s = re.sub(r"\\([A-Za-z]+)", r"\1", s).replace("\\\\", "\n")
    return re.sub(r"[{}]", "", s).strip()


_INLINE = re.compile(r"`(?P<code>[^`\n]+)`|\\\((?P<m1>.+?)\\\)|(?<![\\\w$])\$(?P<m2>[^\s$](?:[^$\n]*[^\s$])?)\$(?!\w)|"
                     r"\*\*(?P<bold>[^*\n]+)\*\*|(?<![\w*])\*(?P<it>[^*\s](?:[^*\n]*[^*\s])?)\*(?![\w*])")


def _inline(line: str, base: tuple) -> list:
    out, pos = [], 0
    for m in _INLINE.finditer(line):
        if m.start() > pos:
            out.append((line[pos:m.start()], base))
        if m["code"]:
            out.append((m["code"], base + ("code",)))
        elif m["m1"] or m["m2"]:
            out.append((maths(m["m1"] or m["m2"]), base + ("maths",)))
        elif m["bold"]:
            out += _inline(m["bold"], base + ("bold",))
        else:
            out += _inline(m["it"], base + ("italic",))
        pos = m.end()
    if pos < len(line):
        out.append((line[pos:], base))
    return out


def render(text: str) -> list[tuple[str, tuple]]:
    """[(text, (styles...))]. A code block is one piece styled ("block",), so it can be given a copy button."""
    out = []
    for i, part in enumerate(re.split(r"```", text.strip("\n"))):
        if i % 2:                                        # inside a fence (or one still being written)
            first, nl, rest = part.partition("\n")
            code = rest if nl and re.fullmatch(r"[\w+#.-]*\s*", first) else part
            if code.strip():
                out.append((code.strip("\n"), ("block",)))
            continue
        part = re.sub(r"\\\[(.+?)\\\]|\$\$(.+?)\$\$", lambda m: "\n\x00" + maths(m[1] or m[2]).replace("\n", "\n\x00") + "\n",
                      part, flags=re.DOTALL)
        lines = re.sub(r"\n{3,}", "\n\n", part.strip("\n")).split("\n") if part.strip() else []
        for n, line in enumerate(lines):
            end = "\n" if n < len(lines) - 1 else ""
            if line.startswith("\x00"):
                out.append((line[1:] + end, ("display",)))
            elif re.fullmatch(r"\s*(-{3,}|\*{3,})\s*", line):
                out.append(("─" * 12 + end, ("dim",)))
            elif m := re.match(r"#{1,6}\s+(.*)", line):
                out += _inline(m[1], ("heading",)) + [(end, ())]
            elif m := re.match(r"(\s*)[-*•]\s+(.*)", line):
                out += [("•  ", ("bullet",))] + _inline(m[2], ("bullet",)) + [(end, ())]
            else:
                out += _inline(line.rstrip(), ()) + [(end, ())]
    return [(t, s) for t, s in out if t]
