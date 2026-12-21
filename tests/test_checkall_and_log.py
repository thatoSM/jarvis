"""PR 7: checkall never calls "nothing heard" a PASS; the rotating log hides keys and passwords."""
import logging
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("GEMINI_API_KEY", "test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jarvis import checkall, logtee  # noqa: E402

RATE = 16000


def tone(hz, seconds=1.5, amp=0.3):
    t = np.arange(int(seconds * RATE)) / RATE
    return (amp * np.sin(2 * np.pi * hz * t)).astype(np.float32)


def room(seconds=2, level=0.002, seed=0):
    return (level * np.random.default_rng(seed).standard_normal(int(seconds * RATE))).astype(np.float32)


class Tone(unittest.TestCase):
    def test_a_recorded_tone_is_heard(self):
        ok, ratio = checkall.tone_heard(room(), room(1.5, seed=1) + tone(1000))
        self.assertTrue(ok)
        self.assertGreater(ratio, 100)

    def test_silence_is_never_heard_and_gets_a_reason(self):
        silent = np.zeros(int(1.5 * RATE), dtype=np.float32)
        ok, _ = checkall.tone_heard(room(), silent)
        self.assertFalse(ok)
        self.assertIn("silence", checkall.why_not_heard(room(), silent))

    def test_room_noise_alone_is_not_the_tone(self):
        ok, _ = checkall.tone_heard(room(), room(1.5, level=0.003, seed=2))
        self.assertFalse(ok)
        self.assertIn("headphones", checkall.why_not_heard(room(), room(1.5, level=0.05, seed=2)))

    def test_a_very_quiet_mic_is_named(self):
        self.assertIn("very quiet", checkall.why_not_heard(room(), room(1.5, level=0.002, seed=3)))


class Report(unittest.TestCase):
    def test_report_lists_every_status_and_a_crashing_check_is_a_fail(self):
        def boom(state, say):
            raise RuntimeError("kaput")

        def skip(state, say):
            return checkall.Result("Thing", checkall.SKIP, "no desktop")
        results = checkall.run_all(say=lambda *_: None, checks=[("a", boom), ("b", skip), ("c", lambda s, say: [checkall.Result("X", checkall.PASS, "ok")])])
        self.assertEqual([r.status for r in results], ["FAIL", "NOT TESTED", "PASS"])
        text = checkall.format_report(results, when="now")
        self.assertIn("1 PASS, 1 FAIL, 1 NOT TESTED", text)
        self.assertIn("kaput", text)
        self.assertIn("Close your documents", text)

    def test_question_picture_is_a_jpeg(self):
        data = checkall.render_question("f has domain [-4,0]", ["A", "B"])
        self.assertEqual(data[:2], b"\xff\xd8")


class Log(unittest.TestCase):
    def test_keys_tokens_and_passwords_are_hidden(self):
        os.environ["GEMINI_API_KEY"] = "AIzaSyFAKEFAKEFAKEFAKEFAKEFAKE12345"
        self.addCleanup(os.environ.__setitem__, "GEMINI_API_KEY", "test")
        for raw in ("key is AIzaSyFAKEFAKEFAKEFAKEFAKEFAKE12345 ok", "password=hunter2 next", "Authorization: Bearer abc123def", "api_key: sk-123456",
                    "token eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiIxMjM0NTY3ODkwIn0.abcdefghijk", "gsk_abcdefghijklmnopqrstuvwx"):
            out = logtee.redact(raw)
            for secret in ("AIzaSyFAKE", "hunter2", "abc123def", "sk-123456", "eyJhbGci", "gsk_abcdef"):
                self.assertNotIn(secret, out, raw)
        self.assertEqual(logtee.redact("what time is it"), "what time is it")

    def test_prints_reach_the_file_and_it_rotates(self):
        path = Path(tempfile.mkdtemp()) / "logs" / "jarvis.log"
        real_out, real_err = sys.stdout, sys.stderr
        try:
            self.assertEqual(logtee.install(path), path)
            print("hello log password=secret123")
            handler = logging.getLogger("jarvis.log").handlers[0]
            handler.flush()
            self.assertEqual(handler.maxBytes, 1_000_000)
            self.assertEqual(handler.backupCount, 3)
        finally:
            sys.stdout, sys.stderr = real_out, real_err
            logging.getLogger("jarvis.log").handlers[0].close()
        text = path.read_text(encoding="utf-8")
        self.assertIn("hello log", text)
        self.assertNotIn("secret123", text)

    def test_logs_are_never_committed(self):
        ignore = (Path(__file__).resolve().parent.parent / ".gitignore").read_text()
        for pattern in ("logs/", "*.log", "*.wav"):
            self.assertIn(pattern, ignore)


if __name__ == "__main__":
    unittest.main()
