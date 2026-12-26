"""Every test, a few at a time:  python run_tests.py"""
import re
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent


def run(name):
    p = subprocess.run([sys.executable, "-X", "utf8", "-m", "unittest", f"tests.{name}"], cwd=ROOT, capture_output=True,
                       text=True, encoding="utf-8", errors="replace", timeout=120)
    return name, p.returncode, p.stderr


if __name__ == "__main__":
    names = sorted(f.stem for f in (ROOT / "tests").glob("test_*.py"))
    total = bad = 0
    with ThreadPoolExecutor(4) as pool:
        for name, code, out in pool.map(run, names):
            n = int((re.search(r"Ran (\d+)", out) or [0, 0])[1])
            total += n
            bad += code != 0
            print(f"{'ok  ' if code == 0 else 'FAIL'} {name} ({n})")
            if code:
                print(out[-3000:])
    print(f"{total} tests, {'all passed' if not bad else f'{bad} file(s) failed'}")
    sys.exit(bool(bad))
