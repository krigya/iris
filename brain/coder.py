"""Writes code the way a person does: write it, run it, read the error, fix it. Small models get far more right this way.

Code is only ever run if it sticks to maths and data-handling modules, with no files, network or other programs, in an
empty temporary folder, for a few seconds. Anything else is checked for mistakes in the syntax but never run."""
import ast
import os
import re
import subprocess
import sys
import tempfile

SAFE = {"math", "cmath", "itertools", "collections", "heapq", "functools", "bisect", "re", "numpy", "typing", "dataclasses",
        "operator", "string", "random", "statistics", "fractions", "decimal", "datetime", "enum", "abc", "copy", "textwrap", "json", "time"}
_NAMES = {"open", "exec", "eval", "compile", "input", "__import__", "globals", "locals", "vars", "getattr", "setattr", "delattr",
          "breakpoint", "__builtins__", "__loader__", "__spec__", "memoryview"}
_ATTRS = {"save", "savez", "savez_compressed", "savetxt", "tofile", "load", "loadtxt", "genfromtxt", "fromfile", "memmap", "ctypeslib",
          "f2py", "DataSource", "lib", "testing", "distutils", "sys", "os", "modules", "dump", "open_memmap"}
ROUNDS = 3
SECONDS = 8

WRITE = """Write Python 3 for this request:
{request}

Rules:
- Reply with ONE code block and nothing else.
- Keep the code short and simple. No reasoning, notes to yourself or alternatives in comments; decide first, then write.
- Use only the standard library and numpy unless he asks for something else.
- For physics or numerical code, make one check a simple case with a known exact answer (such as no drag), with a sensible
  tolerance, and never guess a number you haven't worked out.
- If you define functions or classes, finish with 3 to 5 short assert lines on small cases whose answers you are certain of,
  including one edge case, under the line: # checks"""
FIX = """Running that gave:
{error}

Work out the cause, then reply with the whole corrected program in ONE code block, checks included. If a check itself is
wrong, correct the check. Keep it short."""


def extract(text: str) -> str:
    blocks = re.findall(r"```(?:python|py)?[ \t]*\n(.*?)(?:```|\Z)", text, re.DOTALL | re.IGNORECASE)
    return (max(blocks, key=len) if blocks else text).strip()


def unsafe(tree: ast.AST) -> str | None:
    """Why this mustn't be run, or None."""
    for n in ast.walk(tree):
        if isinstance(n, (ast.Import, ast.ImportFrom)):
            mods = [a.name for a in n.names] if isinstance(n, ast.Import) else [n.module or ""]
            for m in mods:
                if m.split(".")[0] not in SAFE or (n.__class__ is ast.ImportFrom and any(a.name in _ATTRS for a in n.names)):
                    return f"it uses {m.split('.')[0] or 'a local module'}"
        elif isinstance(n, ast.Name) and n.id in _NAMES:
            return f"it uses {n.id}"
        elif isinstance(n, ast.Attribute) and (n.attr in _ATTRS or n.attr.startswith("__") and n.attr not in ("__init__", "__name__", "__class__")):
            return f"it uses .{n.attr}"
    return None


class _ShowValues(ast.NodeTransformer):
    """assert f(2) == 4  ->  the same, but failing says "f(2) == 4 failed: the left side was 5, the right side was 4"."""

    def visit_Assert(self, node):
        t = node.test
        if isinstance(t, ast.Compare) and len(t.ops) == 1:
            why = f"{ast.unparse(t)} failed: the left side was {{!r}}, the right side was {{!r}}"
            node.msg = ast.Call(ast.Attribute(ast.Constant(why.replace("{", "{{").replace("}", "}}").replace("{{{{!r}}}}", "{!r}")
                                                           .replace("{{!r}}", "{!r}")), "format", ast.Load()),
                                [t.left, t.comparators[0]], [])
        elif node.msg is None:
            node.msg = ast.Constant(f"{ast.unparse(t)} was false")
        return node


def run(code: str) -> tuple[str, str]:
    """('ok' | 'error' | 'not run', what it printed or what went wrong)."""
    try:
        tree = ast.parse(code)
    except SyntaxError as e:
        return "error", f"SyntaxError on line {e.lineno}: {e.msg}"
    if why := unsafe(tree):
        return "not run", why
    with tempfile.TemporaryDirectory() as d:
        path = os.path.join(d, "answer.py")
        with open(path, "w", encoding="utf-8") as f:
            f.write(ast.unparse(ast.fix_missing_locations(_ShowValues().visit(tree))))
        env = {k: os.environ[k] for k in ("SYSTEMROOT",) if k in os.environ}
        try:
            p = subprocess.run([sys.executable, "-I", path], cwd=d, capture_output=True, text=True, timeout=SECONDS, env=env,
                               stdin=subprocess.DEVNULL, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
        except subprocess.TimeoutExpired:
            return "error", f"It was still running after {SECONDS} seconds: an endless loop, or far too slow."
    if p.returncode:
        lines = [ln.replace(path, "answer.py") for ln in p.stderr.strip().splitlines()]
        return "error", "\n".join(lines[-6:])[-900:]
    return "ok", p.stdout[-1500:].strip()


def write(request: str, ask, history: list | None = None, stop=lambda: None) -> tuple[str, str, str]:
    """(code, 'ok' | 'error' | 'not run', detail). ask(messages) returns the model's reply; stop() may raise."""
    messages = list(history or []) + [{"role": "user", "content": WRITE.format(request=request)}]
    best = None
    for n in range(ROUNDS):
        stop()
        code = extract(ask(messages))
        stop()
        status, detail = run(code)
        if status != "error":
            return code, status, detail
        # keep the version that got furthest: one that at least runs beats one with broken syntax
        if best is None or best[2].startswith("SyntaxError"):
            best = (code, status, detail)
        messages = messages[:len(history or []) + 1] + [{"role": "assistant", "content": f"```python\n{code}\n```"},
                                                         {"role": "user", "content": FIX.format(error=detail)}]
    return best


def without_checks(code: str) -> str:
    """The program itself, without the asserts she used to test it."""
    return re.split(r"\n#\s*checks?\b.*", code, maxsplit=1, flags=re.IGNORECASE)[0].rstrip()
