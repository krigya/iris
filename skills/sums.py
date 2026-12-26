"""Plain arithmetic and primes, worked out exactly. Anything with letters or words left over goes to the brain."""
import ast
import math
import operator
import re

from . import skill

_OPS = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv,
        ast.Pow: operator.pow, ast.Mod: operator.mod, ast.USub: operator.neg, ast.UAdd: operator.pos}
_WORDS = ((r"\bmultiplied by\b|\btimes\b|(?<=[\d)]) ?x ?(?=[\d(])|×", "*"), (r"\bdivided by\b|\bover\b|÷", "/"), (r"\bplus\b", "+"),
          (r"\bminus\b|−", "-"), (r"\bto the power (?:of )?|\^", "**"), (r"\bsquared\b", "**2"), (r"\bcubed\b", "**3"),
          (r"(\d+(?:\.\d+)?) ?(?:%|percent) of ", r"\1/100*"), (r"(?:\bthe )?\bsquare root of (\d+(?:\.\d+)?)|√(\d+(?:\.\d+)?)", r"(\1\2)**0.5"))


def _work_out(node):
    if isinstance(node, ast.Expression):
        return _work_out(node.body)
    if isinstance(node, ast.Constant) and type(node.value) in (int, float):
        return node.value
    if isinstance(node, ast.BinOp) and type(node.op) in _OPS:
        a, b = _work_out(node.left), _work_out(node.right)
        if isinstance(node.op, ast.Pow) and (abs(b) > 200 or abs(a) > 1e6):
            raise ValueError("too big")
        return _OPS[type(node.op)](a, b)
    if isinstance(node, ast.UnaryOp) and type(node.op) in _OPS:
        return _OPS[type(node.op)](_work_out(node.operand))
    raise ValueError("not arithmetic")


def calculate(text: str):
    """The exact value, or None if it isn't plain arithmetic."""
    t = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    for pattern, sub in _WORDS:
        t = re.sub(pattern, sub, t)
    if not re.fullmatch(r"[\d\s.+\-*/%()]+", t) or not re.search(r"[\d)]\s*(?:\*\*|[+\-*/%])", t) or len(t) > 100:
        return None
    try:
        return _work_out(ast.parse(t.strip(), mode="eval"))
    except (SyntaxError, ValueError, ZeroDivisionError, OverflowError, RecursionError):
        return None


def say(v) -> str:
    if isinstance(v, float) and v.is_integer() and abs(v) < 1e15:
        v = int(v)
    if isinstance(v, int):
        return f"{v:,}" if abs(v) < 1e15 else f"about {v:.4g}" if abs(v) < 1e300 else "enormous"
    return f"{v:.6g}"


@skill(r"(?:what(?:'s| is)|whats|calculate|work out|how much is|compute)? ?(?P<sum>[\d(√].*|the square root of [\d.]+)(?: ?=)?")
def arithmetic(m, remote):
    v = calculate(m["sum"].strip(" ="))
    return None if v is None or isinstance(v, complex) else f"{say(v)}."


@skill(r"is (?P<n>[\d,]{1,15}) (?:a )?prime(?: number)?")
def prime(m, remote):
    n = int(m["n"].replace(",", ""))
    if n > 10 ** 12:
        return None
    if n < 2:
        return f"No, {n} isn't prime."
    d = next((d for d in range(2, math.isqrt(n) + 1) if n % d == 0), None)
    return f"No, {n:,} is {d:,} times {n // d:,}." if d else f"Yes, {n:,} is prime."
