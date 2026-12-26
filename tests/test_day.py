"""Reminders, weather and the morning briefing. No network:  python -m unittest tests.test_day -v"""
import json
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import skills
from integrations import calendars, weather
from skills import briefing, reminders, timers
from tests.test_skills import Base

NOW = datetime(2026, 12, 23, 14, 10)            # a Wednesday afternoon


class Reminders(Base):
    def test_when(self):
        D = lambda d, h, m=0: datetime(2026, 12, d, h, m)
        for t, want in {"at 6": D(23, 18), "at 6pm": D(23, 18), "at 18:30": D(23, 18, 30), "at 9": D(23, 21), "at 9am": D(24, 9),
                        "tomorrow at 9": D(24, 9), "tomorrow": D(24, 9), "tonight": D(23, 20),
                        "in 10 minutes": NOW + timedelta(minutes=10), "friday at 3pm": D(25, 15), "on friday": D(25, 9),
                        "at half past four": D(23, 16, 30), "at noon": D(24, 12), "at 2": D(24, 14), "tomorrow evening": D(24, 18),
                        "at 7:15 tomorrow": D(24, 7, 15)}.items():
            with self.subTest(t):
                self.assertEqual(reminders.parse_when(t, NOW), want, t)

        self.assertIsNone(reminders.parse_when("at some point", NOW))

    def test_set_list_ring_cancel(self):
        self.assertIn("call your mum", skills.handle("remind me to call my mum in 2 hours"))
        self.assertIn("Submit the PHAS0004 sheet", skills.handle("Remind me tomorrow at 9 to Submit the PHAS0004 sheet"))
        self.assertEqual(len(timers.running()), 2)
        self.assertIn("mum", skills.handle("what are my reminders").lower())
        self.assertIn("any timers", skills.handle("how long is left on my timer"))         # reminders aren't timers
        self.assertEqual(skills.handle("cancel the reminder about mum"), "Reminder cancelled.")
        self.assertEqual(len(timers.running()), 1)
        said = []
        with mock.patch.object(timers, "on_ring", said.append):
            timers._ring(timers.running()[0][0])
        self.assertEqual(said, ["Agastya, reminder: Submit the PHAS0004 sheet."])

    def test_missed_while_off(self):
        end = time.time() - 26 * 3600
        timers.STORE.write_text(json.dumps({"next_id": 5, "timers": [{"id": 1, "seconds": 60, "end": end, "label": "call Tom"},
                                                                     {"id": 2, "seconds": 60, "end": end}]}))
        said = []
        with mock.patch.object(timers, "_loaded", False), mock.patch.object(timers, "on_ring", said.append):
            timers.restore()
        self.assertEqual(len(said), 1)
        self.assertIn("call Tom", said[0])

    def test_needs_a_time(self):
        self.assertIn("When", skills.handle("remind me to buy milk"))
        self.assertEqual(timers.running(), [])

    def test_actually_make_it_30(self):
        self.assertIsNone(skills.handle("actually make it 30"))                              # nothing to change
        skills.handle("set a timer for 20 minutes")
        self.assertEqual(skills.handle("Actually, make it 30"), "Changed it to 30 minutes.")
        self.assertEqual([t["seconds"] for _, t in timers.running()], [1800])
        self.assertEqual(skills.handle("no make it 45 seconds"), "Changed it to 45 seconds.")


def forecast(wet=()):
    return {"current": {"temperature_2m": 8.6, "weather_code": 3},
            "daily": {"temperature_2m_max": [9.4, 7.1], "temperature_2m_min": [4, 2], "weather_code": [61, 0]},
            "hourly": {"precipitation_probability": [80 if h in wet else 5 for h in range(48)]}}


class Weather(Base):
    def test_rain(self):
        d = forecast(wet=(16, 17, 18, 34))
        self.assertEqual(weather.rain(0, NOW, d), "rain likely from 4 pm until 7 pm")
        self.assertEqual(weather.rain(0, NOW.replace(hour=20), d), "")
        self.assertEqual(weather.rain(1, NOW, d), "rain likely from 10 am until 11 am")

    def test_answers(self):
        with mock.patch.object(weather, "forecast", return_value=forecast()):
            self.assertIn("9 degrees and cloudy", skills.handle("what's the weather like"))
            self.assertTrue(skills.handle("do i need an umbrella tomorrow").startswith("No"))
            self.assertIn("Tomorrow looks clear", skills.handle("whats the weather tomorrow"))
        with mock.patch.object(weather, "forecast", side_effect=OSError):
            self.assertIn("can't get the weather", skills.handle("will it rain today"))


class Briefing(Base):
    def test_the_whole_thing(self):
        ev = lambda t, h, d=24, src="UCL timetable", mins=60: {"source": src, "title": t, "all_day": False, "location": "",
                                                              "start": datetime(2026, 12, d, h), "end": datetime(2026, 12, d, h) + timedelta(minutes=mins)}
        events = [ev("Mathematical Methods", 11), ev("PHAS0004 problem sheet is due", 16, 25, "Moodle", 0)]
        with mock.patch.object(weather, "forecast", return_value=forecast(wet=(14, 15, 16))), \
             mock.patch.object(calendars, "connected_sources", return_value=["x"]), \
             mock.patch.object(calendars, "events_between", return_value=(events, [])):
            self.assertEqual(briefing.build(datetime(2026, 12, 24, 8, 30)),
                             "Morning. Rain likely from 2 pm until 5 pm, high of 9. You've got Mathematical Methods at 11 am. "
                             "PHAS0004 problem sheet is due tomorrow at 4 pm.")

    def test_says_when_moodle_is_unreachable(self):
        with mock.patch.object(weather, "forecast", return_value=forecast()), \
             mock.patch.object(calendars, "connected_sources", return_value=["x"]), \
             mock.patch.object(calendars, "events_between", return_value=([], ["Moodle: HTTPError"])):
            out = briefing.build(datetime(2026, 12, 24, 8, 30))
        self.assertIn("Nothing on your timetable today. I can't see your deadlines", out)
        self.assertEqual(calendars.short_title("Waves, Optics and Acoustics Level 4 [Lecture]"), "Waves, Optics and Acoustics")
        self.assertEqual(calendars.short_title("Maths"), "Maths")

    def test_still_works_when_everything_is_down(self):
        with mock.patch.object(weather, "forecast", side_effect=OSError), \
             mock.patch.object(calendars, "connected_sources", side_effect=OSError):
            self.assertEqual(briefing.build(datetime(2026, 12, 24, 8, 30)), "Morning.")

    def test_once_a_day_and_never_over_a_game(self):
        from voice import loop
        v, saved = loop.VoiceLoop(mock.Mock()), {}
        with mock.patch("chat_window.load_settings", lambda: saved), mock.patch.object(loop.window, "full_screen", return_value=False) as game:
            nine = datetime(2026, 12, 24, 9)
            self.assertTrue(v._briefing_due(nine, idle=5))
            self.assertFalse(v._briefing_due(nine, idle=900))              # he isn't there
            self.assertFalse(v._briefing_due(nine.replace(hour=2), idle=5))
            game.return_value = True
            self.assertFalse(v._briefing_due(nine, idle=5))
            game.return_value = False
            saved["briefed"] = "2026-12-24"
            self.assertFalse(v._briefing_due(nine, idle=5))


if __name__ == "__main__":
    unittest.main()
