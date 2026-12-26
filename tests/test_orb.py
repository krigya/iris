"""Orb tests: each state at the right time, recovery from errors, clean quitting. The real windows, kept see-through:
    python -m unittest tests.test_orb -v"""
import json
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as Event
from unittest import mock

import numpy as np

import iris_app
import levels
from orb import LOOKS, OrbModel
from tools import confirm


class Model(unittest.TestCase):
    def run_for(self, m, seconds, level=0.0):
        for _ in range(int(seconds * 60)):
            m.step(1 / 60, level)

    def test_every_state_looks_different_without_colour(self):
        seen = {}
        for s in LOOKS:
            m = OrbModel()
            m.set_state(s)
            self.run_for(m, 1.9 if s == "thinking" else 1.5)
            seen[s] = m.frame(60)[..., 3].astype(int)
        names = list(seen)
        for i, a in enumerate(names):
            for b in names[i + 1:]:
                self.assertGreater(np.abs(seen[a] - seen[b]).mean(), 1.0, (a, b))

    def test_spin_rushes_and_rests_then_lands_upright(self):
        m = OrbModel()
        m.set_state("thinking")
        speeds = []
        for _ in range(180):
            before = m.angle
            m.step(1 / 60)
            speeds.append((m.angle - before) * 60)
        self.assertGreater(max(speeds), 10 * min(speeds))
        self.assertGreater(min(speeds), 0)                         # never stops or goes backwards
        self.run_for(m, .4)
        m.set_state("idle")
        self.run_for(m, 1.5)
        self.assertEqual(m.angle, 0)

    def test_eases_instead_of_snapping(self):
        m = OrbModel()
        m.set_state("idle")
        self.run_for(m, 1)
        start = m.look.copy()
        m.set_state("listening")
        m.step(1 / 60)
        self.assertLess(abs(m.look - start).max(), .1)
        self.run_for(m, .35)
        self.assertLess(abs(m.look - LOOKS["listening"]).max(), .02)

    def test_no_spin_with_animations_off(self):
        m = OrbModel(motion=False)
        m.set_state("thinking")
        self.run_for(m, 1)
        self.assertEqual(m.angle, 0)

    def test_frame_rates(self):
        m = OrbModel()
        for s, fps in (("idle", 15), ("asleep", 15), ("thinking", 60), ("speaking", 60)):
            m.set_state(s)
            self.run_for(m, 1)
            self.assertEqual(m.fps, fps, s)

    def test_no_dark_fringe(self):
        """Premultiplied: a colour can never be brighter than its transparency allows."""
        for s in LOOKS:
            m = OrbModel()
            m.set_state(s)
            self.run_for(m, 1, .8)
            f = m.frame(96).astype(int)
            self.assertTrue((f[..., :3] <= f[..., 3:] + 1).all(), s)


class Levels(unittest.TestCase):
    def test_follows_her_voice(self):
        rate = 24000
        t = np.arange(rate) / rate
        levels.speaking(np.where(t < .5, np.sin(t * 1400) * .5, 0), rate)
        self.assertGreater(levels.current("speaking"), .8)
        with mock.patch.object(levels.time, "monotonic", return_value=time.monotonic() + .7):
            self.assertLess(levels.current("speaking"), .1)
        self.assertEqual(levels.current("idle"), 0)
        levels.silent()
        self.assertEqual(levels.current("speaking"), 0)

    def test_background_noise_does_not_move_it(self):
        levels.heard(.004, .01)
        self.assertEqual(levels.current("listening"), 0)
        levels.heard(.06, .01)
        self.assertGreater(levels.current("listening"), .5)


class Crash(unittest.TestCase):
    def test_restarts_a_few_times_then_gives_up(self):
        with tempfile.TemporaryDirectory() as d, mock.patch.object(iris_app, "RESTARTS", Path(d) / "r.json"):
            self.assertEqual([iris_app.may_restart(1000 + i) for i in range(5)], [True, True, True, False, False])
            self.assertTrue(iris_app.may_restart(2000))

    def test_only_one_at_a_time(self):
        first = mock.Mock()
        second = mock.Mock(bind=mock.Mock(side_effect=OSError))
        with mock.patch.object(iris_app.socket, "socket", side_effect=[first, second]):
            self.assertIs(iris_app.only_one(False), first)
            self.assertIsNone(iris_app.only_one(False))
        with mock.patch.object(iris_app.socket, "socket", side_effect=[second, second, first]), mock.patch.object(iris_app.time, "sleep"):
            self.assertIs(iris_app.only_one(True), first)                # after a crash, it waits its turn


class App(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.file, self.full, self.tray = Path(tmp.name) / "ui.json", False, []
        for p in (mock.patch("config.UI_FILE", self.file), mock.patch.object(iris_app, "log"),
                  mock.patch.object(iris_app.window, "full_screen", lambda: self.full)):
            p.start()
            self.addCleanup(p.stop)
        confirm._pending = None
        self.ui = iris_app.OverlayUI()
        session = mock.Mock(current=None)
        session.ready.is_set.return_value = False
        self.o = iris_app.Overlay(self.ui, self.tray.append, session)
        self.addCleanup(self.o.root.destroy)
        self.o.root.after_cancel(self.o.job)
        self.shown = []
        self.o.layer.show = self.shown.append                  # nothing appears on his screen
        self.o.chat.show = mock.Mock()

    def go(self):
        self.o.checked = self.o.drawn = 0
        self.o._tick()
        return self.o.model.state

    def test_each_state(self):
        for s in ("loading", "idle", "listening", "thinking", "speaking", "asleep", "no mic"):
            self.ui.state(s)
            self.assertEqual(self.go(), s)
        self.assertEqual(self.tray[-1], "no mic")

    def test_waiting_for_yes(self):
        confirm.ask("Press enter in Word?", lambda: "")
        self.ui.state("idle")
        self.ui.confirm("Press enter in Word?")
        self.assertEqual(self.go(), "confirm")
        self.ui.confirm(None)
        self.assertEqual(self.go(), "idle")

    def test_error_until_it_recovers(self):
        self.ui.state("idle")
        self.ui.problem("I can't reach the model.")
        self.assertEqual(self.go(), "error")
        self.o.hover = True
        self.go()
        self.go()
        self.assertEqual(self.o.reply_lbl.cget("text"), "I can't reach the model.")
        self.ui.state("thinking")
        self.assertEqual(self.go(), "thinking")                # still shows what she's doing
        self.ui.state("idle")
        self.ui.problem(None)
        self.assertEqual(self.go(), "idle")

    def test_nothing_drawn_over_a_game(self):
        self.go()
        self.full = True
        self.go()
        self.shown.clear()
        self.go()
        self.assertEqual(self.shown, [])
        self.full = False
        self.go()
        self.assertEqual(len(self.shown), 1)

    def test_click_opens_the_chat_and_drag_moves_it(self):
        self.o._press(Event(x_root=500, y_root=500))
        self.o._drag(Event(x_root=502, y_root=501))
        self.o._release(None)
        self.o.chat.show.assert_called_once()
        x, y = self.o.pos
        self.o._press(Event(x_root=500, y_root=500))
        self.o._drag(Event(x_root=440, y_root=430))
        self.o._release(None)
        self.o.chat.show.assert_called_once()
        self.assertEqual(json.loads(self.file.read_text())["orb"], [x - 60, y - 70])

    def test_comes_back_if_its_monitor_is_gone(self):
        self.o.pos = (-30000, -30000)
        self.go()
        self.assertGreaterEqual(self.o.pos[0], 0)

    def test_quits_cleanly(self):
        self.ui.quit()
        self.ui.state("thinking")
        self.go()
        self.assertFalse(self.o.running)
        self.assertIsNone(self.o.layer)
        self.o.tick()                                          # a late frame does nothing
        iris_app.log.assert_not_called()


if __name__ == "__main__":
    unittest.main()
