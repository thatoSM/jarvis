import os
import tempfile
import unittest
from pathlib import Path

os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")

from jarvis import latency  # noqa: E402


class LatencyTests(unittest.TestCase):
    def test_log_and_summary(self):
        self.assertIn("No latency log", latency.summary())
        for gemini in (1.0, 2.0, 3.0):
            turn = latency.Turn()
            turn.set("transcribe", 0.5)
            turn.set("gemini", gemini)
            turn.set("first_speech", 0.25)
            turn.set("confirm", 9.0)  # waiting for a human must not count toward "to_first_word"
            turn.save("hello")
        text = latency.summary()
        self.assertIn("over 3 requests", text)
        self.assertIn("to_first_word", text)
        self.assertEqual(len(Path(latency.LOG_PATH).read_text().splitlines()), 3)
        row = [l for l in text.splitlines() if l.startswith("to_first_word")][0].split()
        self.assertEqual(float(row[2]), 2.75)  # average of 1.75, 2.75, 3.75

    def test_step_timer(self):
        turn = latency.Turn()
        with turn.step("gemini"):
            pass
        self.assertIn("gemini", turn.steps)


if __name__ == "__main__":
    unittest.main()
