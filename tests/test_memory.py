"""Memory, app time and learning tests. No GPU or Ollama, and never his real files:
    python -m unittest tests.test_memory -v"""
import json
import os
import tempfile
import unittest
from datetime import date, datetime, timedelta
from pathlib import Path
from unittest import mock

import skills
from memory import activity, daily, learn, store
from skills import remember, usage


class Base(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = d = Path(tmp.name)
        for p in (mock.patch.object(activity, "DB_PATH", d / "a.db"), mock.patch.object(store, "FILE", d / "memories.md"),
                  mock.patch.object(daily, "DAILY_DIR", d / "daily"), mock.patch.object(daily, "CONV_DIR", d / "chats"),
                  mock.patch.object(learn, "CURSOR", d / "learned.json"), mock.patch("config.NOTES_FILE", d / "notes.md"),
                  mock.patch("config.log")):
            p.start()
            self.addCleanup(p.stop)
        (d / "daily").mkdir()
        (d / "chats").mkdir()
        remember._LAST["text"] = None

    def used(self, app, start: datetime, mins, title=""):
        con = activity._connect()
        con.execute("INSERT INTO sessions VALUES (?,?,?,?)", (start.timestamp(), start.timestamp() + mins * 60, app, title))
        con.commit()
        con.close()


class Store(Base):
    def test_saves_reads_and_forgets(self):
        self.assertTrue(store.add("His sister is called Riya", "person"))
        self.assertFalse(store.add("his sister is called riya", "person"))
        self.assertIn("## People", store.FILE.read_text(encoding="utf-8"))
        self.assertEqual(store.forget("my sister"), ["His sister is called Riya"])
        self.assertNotIn("Riya", store.FILE.read_text(encoding="utf-8"))

    def test_newer_version_replaces_older(self):
        store.add("He studies astrophysics at UCL", "about")
        store.add("He studies astrophysics at UCL, second year", "about")
        self.assertEqual([m["text"] for m in store.load()], ["He studies astrophysics at UCL, second year"])

    def test_hand_edits_are_respected(self):
        store.FILE.write_text("## People\n- Tom is his lab partner\n- [2026-12-01] Riya is his sister (told)\n", encoding="utf-8")
        self.assertEqual([(m["kind"], m["text"]) for m in store.load()],
                         [("person", "Tom is his lab partner"), ("person", "Riya is his sister")])

    def test_old_notes_carry_over(self):
        (self.dir / "notes.md").write_text("- [2026-11-26] Agastya goes to UCL\n", encoding="utf-8")
        self.assertIn("goes to UCL", store.picture())

    def test_the_prompt_never_grows_past_its_budget(self):
        for i in range(600):
            store.FILE.parent.mkdir(exist_ok=True)
        store.FILE.write_text("## Events\n" + "".join(f"- [2026-01-01] Event number {i} happened at place{i} (told)\n" for i in range(600))
                              + "## Goals and plans\n- [2026-12-20] He wants a quant internship (told)\n", encoding="utf-8")
        self.assertLessEqual(len(store.picture()), store.PICTURE_CHARS)
        self.assertIn("quant internship", store.picture())            # what matters most always makes it
        self.assertIn("place423", store.recall("place423")[0])        # and the rest can still be found

    def test_recall_searches_diary_and_chats(self):
        (self.dir / "daily" / "2026-11-20.md").write_text("# Friday\n- Revised thermodynamics (2h)\n", encoding="utf-8")
        (self.dir / "chats" / "2026-11-21.jsonl").write_text(json.dumps({"t": "1", "you": "my charger is at Tom's flat", "iris": "x"}) + "\n", encoding="utf-8")
        self.assertIn("[2026-11-20]", store.recall("thermodynamics")[0])
        self.assertIn("Tom's flat", store.recall("where is my charger")[0])
        self.assertEqual(store.recall("submarine"), [])


class Skills(Base):
    def test_remember_and_forget(self):
        self.assertIn("remember", skills.handle("remember that my sister is called Riya"))
        self.assertEqual(store.load()[0]["text"], "His sister is called Riya")
        self.assertIn("Forgotten", skills.handle("forget that"))
        self.assertEqual(store.load(), [])
        self.assertIsNone(skills.handle("forget it"))                  # nothing just saved: he means "never mind"

    def test_questions_are_not_saved(self):
        for t in ("remember when we did that", "do you remember my exam", "remember to buy milk"):
            skills.handle(t)
        self.assertEqual(store.load(), [])


class AppTime(Base):
    def test_exact_answer(self):
        """26 Dec: "37 minutes", copied from another day's diary. It was over three hours."""
        self.used("Rocket League", datetime(2026, 12, 25, 18, 36), 192)
        self.used("Chrome", datetime(2026, 12, 25, 22, 0), 10)
        self.used("Rocket League", datetime(2026, 12, 25, 23, 30), 60)
        out = skills.handle("can u check how long i playes rocket league on 25th dec 2026")
        self.assertIn("3 hours 42 minutes", out)
        self.assertIn("6:36pm to 9:48pm", out)

    def test_says_so_when_nothing_was_recorded(self):
        self.used("Rocket League", datetime(2026, 12, 21, 18, 0), 30)
        self.assertIn("I don't know", skills.handle("how long did i play rl on 13 december 2026"))
        self.used("Chrome", datetime(2026, 12, 13, 18, 0), 30)
        self.assertIn("None", skills.handle("how long did i play rl on 13 december 2026"))

    def test_days(self):
        now = datetime(2026, 12, 26, 14, 0)                            # a Saturday
        for t, d in {"yesterday": 25, "on the 21st": 21, "monday": 21, "on 25th december": 25, "december 3rd": 3,
                     "christmas": 25, "25 dec 2026": 25}.items():
            self.assertEqual(usage.parse_when(t, now)[0], datetime(2026, 12, d), t)
        self.assertEqual(usage.parse_when("30 december", now)[0].year, 2025)
        self.assertIsNone(usage.parse_when("my birthday", now))

    def test_other_questions_go_to_the_brain(self):
        for t in ("how long is the moon away", "how long did i sleep on tuesday", "how much is a coffee"):
            self.assertIsNone(skills.handle(t), t)

    def test_rocket_league_logs_fill_gaps_once(self):
        start = datetime.now().replace(microsecond=0) - timedelta(hours=5)
        f = self.dir / "Launch.log"
        f.write_text(f"Log: Log file open, {start:%d/%m/%Y %H:%M:%S}\nstuff\n", encoding="utf-8")
        os.utime(f, (start.timestamp() + 3600,) * 2)
        self.assertEqual(activity.fill_from_rocket_league(self.dir), 1)
        self.assertEqual(activity.fill_from_rocket_league(self.dir), 0)
        self.assertAlmostEqual(activity.totals(start, datetime.now())[0][0][1], 60, delta=1)


class Learning(Base):
    def test_only_his_own_words(self):
        said = ["my sister Riya is visiting on 3 january"]
        good = "person | His sister is called Riya | my sister Riya"
        self.assertEqual(learn.check(good, said), [("person", "His sister is called Riya")])
        for bad in ("goal | He wants to be an astronaut | i want to be an astronaut",                 # never said it
                    "event | Riya is visiting on 5 January | riya is visiting on 3 january",          # changed the date
                    "project | He runs Project Phoenix with a deployment server | my sister riya is", # invented detail
                    "NONE", "junk"):
            self.assertEqual(learn.check(bad, said), [], bad)

    def test_commands_and_questions_are_not_read(self):
        for m in ("open youtube for me", "can you explain entropy to me", "hi", "how long did i play rl?"):
            self.assertFalse(learn.worth_reading(m), m)
        self.assertTrue(learn.worth_reading("im working on a pulsar project with Tom"))

    def test_catches_up_once_and_starts_from_now(self):
        chat = self.dir / "chats" / f"{date.today()}.jsonl"
        line = lambda t: json.dumps({"t": "1", "you": t, "iris": "x"}) + "\n"
        chat.write_text(line("i really like old jazz records"), encoding="utf-8")
        ask = mock.Mock(return_value="likes | He likes chess | i like chess a lot")
        with mock.patch.object(learn, "_ask", ask):
            self.assertEqual(learn.catch_up(), 0)                      # what was there before is left alone
            chat.write_text(chat.read_text() + line("i like chess a lot"), encoding="utf-8")
            self.assertEqual((learn.catch_up(), learn.catch_up()), (1, 0))
        ask.assert_called_once()

    def test_habits_need_real_data(self):
        self.assertEqual(learn.habits(), [])
        for n in range(1, 5):
            self.used("Rocket League", datetime.now() - timedelta(days=n, hours=1), 120)
        self.assertIn("2h on Rocket League", learn.habits()[0].replace("2h 00m", "2h"))


class Diary(Base):
    def test_an_old_entry_is_not_recent(self):
        for back in (1, 6):
            (self.dir / "daily" / f"{date.today() - timedelta(days=back)}.md").write_text(f"# day {back}\n- x\n", encoding="utf-8")
        self.assertIn("day 1", daily.recent_summaries())
        self.assertNotIn("day 6", daily.recent_summaries())


if __name__ == "__main__":
    unittest.main()
