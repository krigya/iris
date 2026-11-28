"""Make the activity tracker start (hidden) every time you log in to Windows.
    python install_tracker.py            install and start it now
    python install_tracker.py --remove   uninstall"""
import os
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
PYTHONW = ROOT / ".venv" / "Scripts" / "pythonw.exe"
STARTUP = Path(os.environ["APPDATA"]) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
SHORTCUT = STARTUP / "Iris Tracker.lnk"


def install():
    if not PYTHONW.exists():
        sys.exit(f"Can't find {PYTHONW} - run this from C:\\dev\\iris with the venv set up.")
    ps = (f"$s=(New-Object -ComObject WScript.Shell).CreateShortcut('{SHORTCUT}');"
          f"$s.TargetPath='{PYTHONW}';$s.Arguments='\"{ROOT / 'tracker.py'}\"';"
          f"$s.WorkingDirectory='{ROOT}';$s.WindowStyle=7;$s.Save()")
    subprocess.run(["powershell", "-NoProfile", "-Command", ps], check=True)
    subprocess.Popen([str(PYTHONW), str(ROOT / "tracker.py")], cwd=ROOT)
    print(f"Installed: starts at every login ({SHORTCUT}). Running now in the background.")


def remove():
    if SHORTCUT.exists():
        SHORTCUT.unlink()
    print("Removed from startup. To stop the one running now: Task Manager -> 'pythonw.exe' -> End task.")


if __name__ == "__main__":
    remove() if "--remove" in sys.argv else install()
