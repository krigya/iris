"""Gives the GPU back while he's gaming. The brain's memory is freed a little after a full-screen app takes over, and
loaded again when he leaves it. Asking her something in a game still works: she loads, answers, and frees it again.
Timers, volume and everything else done by code never need the brain, so they stay instant."""
import os
import threading
import time

import config

ON = os.getenv("IRIS_FREE_GPU_IN_GAMES", "1") != "0"
SETTLE = 20                   # seconds of full screen before freeing, so a quick glance at a video doesn't count
QUIET = 60                    # seconds after her last answer in a game
released = False              # other background work (memory/learn.py) waits while this is True


class Keeper:
    def __init__(self, free=None, load=None, now=time.monotonic):
        from . import ollama
        self.free, self.load, self.now = free or ollama.unload_models, load or (lambda: None), now
        self.since = None                 # when the full-screen app appeared
        self.last_used = -1e9
        self.working = threading.Lock()

    def tick(self, full_screen: bool, busy: bool):
        """Called about twice a second by the UI. Never blocks: the work happens on a thread."""
        global released
        t = self.now()
        if busy:
            self.last_used, released = t, False           # a request loads the model again by itself
            return
        if not full_screen:
            self.since = None
            if released:
                released = False
                self._do(self.load, "game over, loading the brain again")
            return
        self.since = self.since or t
        if ON and not released and t - self.since >= SETTLE and t - self.last_used >= QUIET:
            released = True
            self._do(self.free, "full-screen app: freed the brain's GPU memory")

    def _do(self, fn, why):
        def run():
            with self.working:
                try:
                    config.log(f"[gpu] {why}")
                    fn()
                except Exception as e:
                    config.log(f"[gpu] {type(e).__name__}: {e}")
        threading.Thread(target=run, daemon=True, name="iris-gpu").start()
