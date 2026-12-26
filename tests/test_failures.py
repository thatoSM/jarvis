"""Record my failures: off by default, 30 s, on this PC only, 30 days."""
import os
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (fake SDK first)
from jarvis import config, failures, mistakes


class Recording(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        for name, value in (("DATA_DIR", self.dir), ("RECORD_FAILURES", True),
                            ("CORRECTIONS_FILE", self.dir / "c.jsonl"),
                            ("ACTION_LOG_FILE", self.dir / "a.jsonl")):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        failures._ring.clear()
        mistakes.note("what is on my screen", "a maths question")

    def test_off_by_default_nothing_is_kept(self):
        self.assertFalse(config._flag("RECORD_FAILURES_UNSET_FOR_TEST", False))
        with mock.patch.object(config, "RECORD_FAILURES", False):
            self.assertIsNone(failures.start(mic=None))
            mistakes.save("that is not it", "what is on my screen", "a maths question", "an email")
        self.assertFalse(failures.folder().exists())

    def test_saves_only_the_last_30_seconds(self):
        for _ in range(40 * failures.RATE // failures.BLOCK):
            failures.feed(np.ones(failures.BLOCK, dtype=np.int16))
        mistakes.save("that is not it", "what is on my screen", "a maths question", "an email")
        (saved,) = failures.folder().iterdir()
        with wave.open(str(saved / "last-30s.wav")) as f:
            self.assertAlmostEqual(f.getnframes() / f.getframerate(), 30.0, delta=0.1)
        self.assertIn("maths question", (saved / "what.json").read_text())
        self.assertTrue((saved / "log.txt").exists())

    def test_old_ones_go_after_30_days_and_delete_my_logs_removes_all(self):
        old = failures.folder() / "old"
        new = failures.folder() / "new"
        old.mkdir(parents=True)
        new.mkdir()
        then = os.path.getmtime(old) - 31 * 86400
        os.utime(old, (then, then))
        failures.prune()
        self.assertEqual([p.name for p in failures.folder().iterdir()], ["new"])
        mistakes.delete_all()
        self.assertFalse(failures.folder().exists())

    def test_the_folder_is_git_ignored(self):
        self.assertIn("failures/", (config.ROOT / ".gitignore").read_text().split())


if __name__ == "__main__":
    unittest.main()
