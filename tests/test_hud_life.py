"""HUD life: the timings of jarvis/app/motion.js, the signals the voice side sends, and daylight worked out offline."""
import datetime
import json
import os
import shutil
import subprocess
import time
import unittest
from pathlib import Path
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import appwindow, daylight, hud, hudpanels, look, stopflag

HERE = Path(__file__).resolve().parent


class Timings(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_every_timing_is_within_a_fifth(self):
        done = subprocess.run(["node", str(HERE / "hud_motion_check.js")], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)


class Signals(unittest.TestCase):
    def setUp(self):
        hud.delete()
        stopflag.clear()
        self.addCleanup(stopflag.clear)

    def counts(self):
        return dict(look.now.counts)

    def test_only_confirmed_results_count(self):
        before = self.counts()
        for ok in (True, False, None):
            step = hud.step_start("open_app", {"name": "notepad"})
            self.assertTrue(hud.running())
            hud.step_end(step, ok)
        after = self.counts()
        self.assertEqual([after[k] - before[k] for k in ("steps", "ok", "fail")], [3, 1, 1])
        self.assertFalse(hud.running())

    def test_a_stop_is_counted(self):
        before = self.counts()["stops"]
        stopflag.request_stop("you said stop")
        self.assertEqual(self.counts()["stops"], before + 1)

    def test_state_and_counts_cross_to_the_app_in_the_levels_file(self):
        hudpanels.levels_file().unlink(missing_ok=True)
        hudpanels._reader = None
        memory = hudpanels._open()
        hudpanels.write_levels(memory, 0.0, 0.5, "speaking", (4, 3, 1, 2))
        with mock.patch.dict(look.now.counts, {"steps": 0, "ok": 0, "fail": 0, "stops": 0}):
            found = appwindow.Api().levels()
        self.assertEqual(found, {"mic": 0.0, "voice": 0.5, "state": "speaking", "steps": 4, "ok": 3, "fail": 1, "stops": 2})
        memory.close()
        hudpanels._reader.close()
        hudpanels._reader = None

    def test_the_page_carries_the_motion_code(self):
        page = appwindow.page()
        self.assertLess(page.index("function makeMotion"), page.index("function makeReactor"))


class Daylight(unittest.TestCase):
    def at(self, hour):
        return datetime.datetime(2026, 12, 27, hour, 0, tzinfo=datetime.timezone.utc).timestamp()

    def test_sunrise_and_sunset_in_december(self):
        rise, fall = daylight.sun_times(datetime.date(2026, 12, 27), *daylight.place("Vereeniging"))
        sast = [datetime.datetime.fromtimestamp(t, datetime.timezone(datetime.timedelta(hours=2))) for t in (rise, fall)]
        self.assertEqual([t.hour for t in sast], [5, 19])  # about 05:20 and 19:05
        self.assertEqual(daylight.day(self.at(10), "vereeniging"), 1.0)
        self.assertEqual(daylight.day(self.at(22), "vereeniging"), 0.0)

    def test_an_unknown_town_changes_nothing(self):
        self.assertIsNone(daylight.day(self.at(10), "atlantis"))
        with mock.patch.dict(os.environ, {"HUD_TOWN": "-26.7,27.9"}):
            self.assertEqual(daylight.day(self.at(10)), 1.0)


if __name__ == "__main__":
    unittest.main()
