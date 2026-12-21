"""FAILURES.md: each failure is caused on purpose here, where a machine without a real PC can cause it."""
import contextlib
import io
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (fake Gemini before jarvis.tools is imported)
from jarvis import health, memory, mic as micmod, speakerid
from jarvis.tools import pc


def quiet():
    return contextlib.redirect_stdout(io.StringIO())


class Files(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)

    def test_a_damaged_database_is_kept_aside_and_jarvis_starts_again(self):
        path = self.dir / "jarvis.db"
        path.write_bytes(b"this is not a database" * 100)
        old = memory._db
        memory._db = None
        try:
            with mock.patch.object(memory, "DB_PATH", path), quiet():
                memory.save_message("user", "hello")
                memory._db.close()
        finally:
            memory._db = old
        self.assertEqual(len(list(self.dir.glob("jarvis.db.damaged-*"))), 1)

    def test_a_damaged_voiceprint_says_how_to_fix_it(self):
        path = self.dir / "voiceprint.npz"
        path.write_bytes(b"half a fi")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertIsNone(speakerid.load_voiceprint(path))
        self.assertIn("-Mode enrol", out.getvalue())

    def test_a_power_cut_during_a_save_leaves_the_old_file(self):
        path = self.dir / "x.json"
        health.write_json(path, {"a": 1})
        with mock.patch.object(os, "replace", side_effect=KeyboardInterrupt), self.assertRaises(KeyboardInterrupt):
            health.write_json(path, {"a": 2})
        self.assertIn('"a": 1', path.read_text())

    def test_low_disk_and_full_disk(self):
        low = health.disk_problem(usage=lambda p: mock.Mock(free=0.5e9))
        self.assertIn("0.5 GB", low)
        self.assertIsNone(health.disk_problem(usage=lambda p: mock.Mock(free=50e9)))
        self.assertIn("disk is full", health.sentence(OSError(28, "No space left on device")))


class Screen(unittest.TestCase):
    def check(self, attr, words):
        with mock.patch.object(health, attr, lambda: True), mock.patch.object(pc.pcmcp, "client", side_effect=AssertionError("must not act")):
            out = pc._call("Click", {"loc": [1, 1]})
        self.assertTrue(pc._blocked(out), out)  # never counted as done
        self.assertIn(words, out)

    def test_locked_screen(self):
        self.check("screen_locked", "locked")

    def test_admin_window(self):
        self.check("window_is_elevated", "administrator")


class Unplugged(unittest.TestCase):
    def test_the_mic_is_waited_for_and_comes_back(self):
        opened = []

        class Stream:
            def __init__(self, fail_after):
                self.left = fail_after

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                self.left -= 1
                if self.left < 0:
                    raise OSError("device unplugged")
                threading_wait()
                return np.zeros((n, 1), dtype=np.float32), False

        def threading_wait():
            import time
            time.sleep(0.002)

        def open_stream():
            opened.append(1)
            return Stream(20 if len(opened) == 1 else 10**9)

        m = micmod.SharedMic(open_stream=open_stream, recover=True)
        m.RETRY_SECONDS = 0.05
        out = io.StringIO()
        with contextlib.redirect_stdout(out), mock.patch.object(m, "_reset_audio", lambda: None):
            with m.listen() as s:
                for _ in range(60):
                    s.read(512)
            m.close()
        self.assertEqual(len(opened), 2)
        self.assertIn("lost the microphone", out.getvalue())
        self.assertIn("is back", out.getvalue())


class Soak(unittest.TestCase):
    def test_a_short_soak(self):
        from jarvis import soak
        result = soak.run(0.2, say=lambda line: None)
        self.assertTrue(result["ok"], result)


if __name__ == "__main__":
    unittest.main()
