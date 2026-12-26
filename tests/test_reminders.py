"""Reminders at a clock time, and timers that a restart does not lose."""
import tempfile
import time
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest import mock

from jarvis.tools import timers


class ReminderTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.said = []
        for name, value in (("FILE", Path(tmp.name) / "timers.json"), ("_notify", self.said.append), ("_timers", {})):
            p = mock.patch.object(timers, name, value)
            p.start()
            self.addCleanup(p.stop)
        p = mock.patch.object(timers.threading, "Timer")  # no real waiting: _look() is the clock going on
        self.timer = p.start()
        self.addCleanup(p.stop)

    def restart(self, later=0.0):
        timers._timers.clear()
        with mock.patch.object(timers.time, "time", return_value=time.time() + later):
            timers.restore()

    def test_every_minute_of_the_day_is_the_next_time_it_is_that_late(self):
        now = datetime.now()
        for minute in range(0, 1440, 7):
            at = f"{minute // 60:02d}:{minute % 60:02d}"
            ends = datetime.fromtimestamp(timers._clock_time(at))
            self.assertEqual(f"{ends:%H:%M}", at)
            self.assertTrue(now < ends <= now + timedelta(days=1, hours=1), at)

    def test_a_date_and_what_he_says(self):
        day = datetime.now() + timedelta(days=1)
        out = timers.set_timer(label="call the dentist", at=f"{day:%Y-%m-%d} 08:00")
        self.assertEqual(out.say, "Reminder called call the dentist set for 08:00 tomorrow.")
        self.assertIn("08:00 tomorrow", timers.list_timers())
        timers._fire(max(timers._timers))
        self.assertEqual(self.said, ["Reminder: call the dentist."])

    def test_a_time_that_is_none_or_past_is_asked_about(self):
        for at in ("soon", "25:00", "2020-01-01 10:00"):
            self.assertEqual(timers.set_timer(at=at).status, "asked", at)
        self.assertFalse(timers._timers)

    def test_a_restart_keeps_them_and_says_what_was_missed(self):
        timers.set_timer(minutes=10, label="pasta")
        timers.set_timer(minutes=60)
        self.restart(later=5)
        self.assertEqual([e["label"] for e in timers._timers.values()], ["pasta", ""])
        self.assertEqual(self.said, [])
        self.restart(later=1200)
        self.assertEqual(len(timers._timers), 1)
        self.assertRegex(self.said[0], r"^While I was off, you missed: pasta at \d\d:\d\d")
        self.restart(later=1300)
        self.assertEqual(len(self.said), 1)  # said once

    def test_cancelled_or_rung_is_gone_after_a_restart(self):
        timers.set_timer(minutes=10, label="pasta")
        timers.cancel_timer("pasta")
        timers.set_timer(minutes=5)
        timers._fire(max(timers._timers))
        self.restart()
        self.assertFalse(timers._timers)

    def test_every_day_and_every_week_go_on(self):
        for every, days in (("day", 1), ("week", 7)):
            timers._timers.clear()
            self.assertIn(f"every {every}", timers.set_timer(label="pills", at="08:00", every=every).say)
            first = datetime.fromtimestamp(next(iter(timers._timers.values()))["ends"])
            with mock.patch.object(timers.time, "time", return_value=first.timestamp() + 1):
                timers._look(max(timers._timers))
                again = datetime.fromtimestamp(next(iter(timers._timers.values()))["ends"])
            self.assertEqual(again, first + timedelta(days=days))
            self.restart(later=30 * 86400)  # off for a month: one line, and the next one is ahead
            self.assertEqual(len(timers._timers), 1)
            self.assertGreater(next(iter(timers._timers.values()))["ends"], time.time() + 29 * 86400)
        self.assertEqual(timers.set_timer(minutes=5, every="day").status, "asked")
        self.assertEqual(timers.set_timer(at="08:00", every="month").status, "asked")

    def test_a_damaged_file_is_not_a_crash(self):
        for text in ("", "{", "[1]", '[{"label": "x"}]'):
            timers.FILE.write_text(text)
            timers.restore()
        self.assertFalse(timers._timers)

    def test_it_rings_by_the_clock_on_the_wall_not_early(self):
        timers.set_timer(minutes=10, label="pasta")
        number = max(timers._timers)
        self.assertLessEqual(self.timer.call_args.args[0], timers.LOOK_AGAIN)
        timers._look(number)
        self.assertEqual(self.said, [])
        with mock.patch.object(timers.time, "time", return_value=time.time() + 601):  # the PC slept for ten minutes
            timers._look(number)
        self.assertEqual(self.said, ["Your pasta timer is done."])


if __name__ == "__main__":
    unittest.main()
