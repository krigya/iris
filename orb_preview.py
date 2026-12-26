"""Try the new orb without Iris:  python orb_preview.py
Click a state to see it. Listening and speaking use pretend sound levels. Drag the orb to try it on other backgrounds."""
import math
import time
import tkinter as tk

from tools import screen  # noqa: F401  (sharp on scaled displays)
from orb import LOOKS, LayeredWindow, OrbModel, animations_on

NAMES = {"confirm": "waiting for my yes", "no mic": "no mic / muted", "asleep": "sleeping", "loading": "starting up"}


def pretend_voice(t: float) -> float:
    """Something like speech: syllables inside phrases, with pauses."""
    phrase = max(0, math.sin(t * 1.3) + .55)
    return min(1, phrase * abs(math.sin(t * 8.1) * .7 + math.sin(t * 13.7) * .4))


class Preview:
    def __init__(self):
        self.root = root = tk.Tk()
        root.title("Iris orb preview")
        root.configure(bg="#151824", padx=14, pady=12)
        root.attributes("-topmost", True)
        self.scale = root.winfo_fpixels("1i") / 96
        size = round(120 * self.scale)
        self.model = OrbModel(motion=animations_on())
        self.auto = tk.BooleanVar(value=False)
        self.motion = tk.BooleanVar(value=self.model.motion)
        for i, s in enumerate(LOOKS):
            tk.Button(root, text=NAMES.get(s, s).capitalize(), width=19, relief="flat", bg="#2a3166", fg="white",
                      activebackground="#5446f0", activeforeground="white", command=lambda s=s: self.pick(s)
                      ).grid(row=i // 2, column=i % 2, padx=4, pady=4)
        opts = dict(bg="#151824", fg="#c8ccda", selectcolor="#1b1f2e", activebackground="#151824", activeforeground="white")
        tk.Checkbutton(root, text="Go through them all", variable=self.auto, **opts).grid(row=6, column=0, sticky="w")
        tk.Checkbutton(root, text="Animations", variable=self.motion, **opts).grid(row=6, column=1, sticky="w")
        self.info = tk.Label(root, bg="#151824", fg="#8b91a5")
        self.info.grid(row=7, column=0, columnspan=2, sticky="w")
        root.update_idletasks()
        x, y = root.winfo_screenwidth() // 2, root.winfo_screenheight()
        root.geometry(f"+{x + size}+{y - root.winfo_reqheight() - 140}")

        self.win = tk.Toplevel(root)
        self.win.overrideredirect(True)
        self.win.attributes("-topmost", True)
        self.win.geometry(f"{size}x{size}+{x - size // 2}+{y - size - 110}")
        self.win.update_idletasks()
        self.layer, self.size = LayeredWindow(int(self.win.wm_frame(), 16), size), size
        self.win.bind("<Button-1>", lambda e: setattr(self, "grab", (e.x, e.y)))
        self.win.bind("<B1-Motion>", lambda e: self.win.geometry(f"+{e.x_root - self.grab[0]}+{e.y_root - self.grab[1]}"))
        self.last, self.auto_at, self.busy, self.frames, self.mark = time.perf_counter(), 0, 0.0, 0, time.perf_counter()
        self.pick("thinking")
        self.tick()

    def pick(self, state):
        self.model.set_state(state)
        self.auto_at = time.perf_counter() + 3.5

    def tick(self):
        now = time.perf_counter()
        if self.auto.get() and now > self.auto_at:
            names = list(LOOKS)
            self.pick(names[(names.index(self.model.state) + 1) % len(names)])
        self.model.motion = self.motion.get()
        self.model.step(now - self.last, pretend_voice(now))
        self.last = now
        self.layer.show(self.model.frame(self.size))
        spent = time.perf_counter() - now
        self.busy, self.frames = self.busy + spent, self.frames + 1
        if now - self.mark > 1:
            self.info.config(text=f"{self.model.state}: {self.frames / (now - self.mark):.0f} fps, "
                                  f"{self.busy / self.frames * 1000:.1f} ms a frame")
            self.busy, self.frames, self.mark = 0.0, 0, now
        self.root.after(max(1, int(1000 / self.model.fps - spent * 1000)), self.tick)


if __name__ == "__main__":
    Preview().root.mainloop()
