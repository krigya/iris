"""Diary tests: she may only write down what really happened.  python -m unittest tests.test_diary -v"""
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

from memory import activity, daily

INVENTED = '- Worked on "Project Phoenix" for 2h 15m\n- Asked to remember: "Check server config"\n- Played Rocket League (30m)'


class Diary(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        for p in (mock.patch.object(activity, "DB_PATH", self.dir / "a.db"), mock.patch.object(daily, "DAILY_DIR", self.dir),
                  mock.patch.object(daily, "CONV_DIR", self.dir), mock.patch("config.log")):
            p.start()
            self.addCleanup(p.stop)
        self.slot = mock.Mock(params=lambda: {})
        self.slot.client.messages.create.return_value = NS(content=[NS(type="text", text=INVENTED)])

    def used(self, app, title, minutes):
        con = activity._connect()
        t = datetime(2026, 12, 22, 0, 0).timestamp()
        con.execute("INSERT INTO sessions VALUES (?,?,?,?)", (t, t + minutes * 60, app, title))
        con.commit()
        con.close()

    def entry(self):
        daily.write_summary(self.slot, "2026-12-22")
        f = self.dir / "2026-12-22.md"
        return f.read_text(encoding="utf-8") if f.exists() else None

    def test_a_nearly_empty_day_is_written_by_code(self):
        """22 Dec: 4 minutes of a game became "Project Phoenix", an assignment and a team meeting."""
        self.used("RainbowSix", "Rainbow Six", 4)
        text = self.entry()
        self.slot.client.messages.create.assert_not_called()
        self.assertIn("RainbowSix 4m", text)
        self.assertNotIn("Phoenix", text)

    def test_invented_names_are_dropped(self):
        self.used("Rocket League", "Rocket League", 60)
        text = self.entry()
        self.assertNotIn("Phoenix", text)
        self.assertNotIn("server config", text)
        self.assertIn("Rocket League", text)

    def test_real_names_are_kept(self):
        line = "- Read “PHAS0004_PST4.pdf” (20m)"
        self.assertEqual(daily.only_true(line, "Chrome: PHAS0004_PST4.pdf"), line)

    def test_nothing_recorded_means_no_entry(self):
        self.assertIsNone(self.entry())


if __name__ == "__main__":
    unittest.main()
