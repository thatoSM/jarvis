"""Usage, care and internet: counted on this PC, one warning each, nothing removed without a yes."""
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis.browser import engine
from jarvis import checkpoint, confirm, features, localcmd, usage


class Usage(unittest.TestCase):
    def setUp(self):
        usage._file().unlink(missing_ok=True)
        usage._alerted.clear()
        features.set_on("usage", True)
        before = confirm._confirmer
        self.answer, self.asked = False, []
        confirm.set_confirmer(lambda q: self.asked.append(q) or self.answer)
        for undo in (lambda: confirm.set_confirmer(before), lambda: features.set_on("usage", False), lambda: usage._file().unlink(missing_ok=True)):
            self.addCleanup(undo)

    def say(self, words):
        confirm.begin_turn(words)
        return checkpoint.local(localcmd.try_local(words))

    def test_counting_pickups_and_one_warning(self):
        warnings, away = [], False
        self.say("limit chrome to 1 minutes")
        for i in range(30):
            away = usage.record("chrome", 0, away, notify=warnings.append)
        away = usage.record("chrome", 1000, away)
        usage.record("code", 0, away)
        self.assertEqual(len(warnings), 1)
        said = self.say("my usage today")
        self.assertIn("chrome 2 minutes", said)
        self.assertIn("1 pickups", said)

    def test_alert_once_until_it_clears(self):
        told = []
        bad, good = {"online": False, "disk_used": 50, "gpu_temp": 40}, {"online": True, "disk_used": 50, "gpu_temp": 40}
        for reading in (bad, bad, good, bad):
            usage.alert(reading, told.append)
        self.assertEqual(told, ["The internet is down."] * 2)

    def test_clean_up_lists_asks_and_only_recycles(self):
        with tempfile.TemporaryDirectory() as folder:
            old = Path(folder, "old.zip")
            old.write_text("x")
            os.utime(old, (1, 1))
            Path(folder, "new.zip").write_text("x")
            found = usage.old_files(folder)
            self.assertEqual([p.name for p, _ in found], ["old.zip"])
            with mock.patch.object(usage, "old_files", lambda: found), mock.patch.object(usage, "recycle", lambda paths: paths[0].unlink() or True) :
                self.assertEqual(self.say("clean up my downloads"), "I moved nothing.")
                self.assertTrue(old.exists())
                self.answer = True
                self.assertIn("Recycle Bin", self.say("clean up my downloads"))
            self.assertIn("old.zip", self.asked[-1])

    def test_bottleneck_sentence(self):
        self.assertIn("Wi-Fi", usage.why_slow({"signal": 30, "link": 20}, 5, 40))
        self.assertIn("router", usage.why_slow({}, 80, 100))
        self.assertIn("website", usage.why_slow({"signal": 90, "link": 200}, 3, 40))
        self.assertIn("not answering", usage.why_slow({}, 3, None))

    def test_speed_test_says_the_number_it_read_or_that_it_has_none(self):
        with mock.patch.object(engine, "on_page", lambda fn, timeout: ("48", "Mbps")):
            self.assertIn("48 megabits per second", self.say("speed test"))
        for broken in (mock.Mock(side_effect=TimeoutError("no answer")), lambda fn, timeout: ("", "")):
            with mock.patch.object(engine, "on_page", broken):
                self.assertIn("did not finish", self.say("speed test"))

    def test_nothing_is_counted_under_test_or_when_off(self):
        usage.start()
        self.assertIsNone(usage._thread["it"])
        features.set_on("usage", False)
        self.assertIsNone(features.try_local("my usage today"))


if __name__ == "__main__":
    unittest.main()
