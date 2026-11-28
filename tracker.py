"""Standalone activity tracker - runs hidden in the background from Windows login.
Install / remove:  python install_tracker.py   /   python install_tracker.py --remove"""
from datetime import datetime

import config
from memory import activity

LOG = config.MEMORY_DIR / "tracker.log"


def log(msg):
    with open(LOG, "a", encoding="utf-8") as f:
        f.write(f"{datetime.now():%Y-%m-%d %H:%M} {msg}\n")


if __name__ == "__main__":
    log("tracker started")
    activity.run_forever(log)
