"""Create 'Iris' shortcuts (Start menu + Desktop) that launch Iris with no terminal.
    python install_iris.py              Start menu + Desktop
    python install_iris.py --startup    also start Iris automatically when you log in
    python install_iris.py --remove     remove all Iris shortcuts"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
PROGRAMS = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs"
DESKTOP = Path(os.path.expandvars(r"%OneDrive%\Desktop"))
if not DESKTOP.exists():
    DESKTOP = Path.home() / "Desktop"
PLACES = {"start": PROGRAMS / "Iris.lnk", "desktop": DESKTOP / "Iris.lnk", "startup": PROGRAMS / "Startup" / "Iris.lnk"}


def shortcut(path: Path):
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{path}');"
          f"$s.TargetPath='{PYTHONW}';$s.Arguments='\"{ROOT / 'iris_app.py'}\"';"
          f"$s.IconLocation='{ROOT / 'assets' / 'iris.ico'}';"
          f"$s.WorkingDirectory='{ROOT}';$s.Description='Iris';$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    print(f"Created {path}")


if __name__ == "__main__":
    if "--remove" in sys.argv:
        for p in PLACES.values():
            if p.exists():
                p.unlink()
                print(f"Removed {p}")
        sys.exit()
    if not PYTHONW.exists():
        sys.exit(f"Can't find {PYTHONW} - run this from C:\\dev\\iris with the venv set up.")
    shortcut(PLACES["start"])
    shortcut(PLACES["desktop"])
    if "--startup" in sys.argv:
        shortcut(PLACES["startup"])
    print("Done. Search 'Iris' in the Start menu or use the desktop icon.")
