"""PR 2: microphone choice and short clips are not judged by the voice lock."""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import numpy as np

os.environ.setdefault("GEMINI_API_KEY", "test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jarvis import config, micpick, speakerid  # noqa: E402


def tone(seconds, amp, noise=0.001, rate=16000, seed=1):
    rng = np.random.default_rng(seed)
    n = int(seconds * rate)
    x = noise * rng.standard_normal(n)
    t = np.arange(n) / rate
    x[n // 4: n // 2] += amp * np.sin(2 * np.pi * 220 * t[n // 4: n // 2])  # a "voice" in the middle, quiet room around it
    return np.clip(x, -1, 1).astype(np.float32)


class MicChoice(unittest.TestCase):
    def test_measure_separates_voice_from_room(self):
        m = micpick.measure(tone(5, 0.2))
        self.assertGreater(m["snr"], 20)
        self.assertEqual(m["clipped"], 0.0)

    def test_best_prefers_clear_voice_and_ignores_silent_and_clipping_devices(self):
        results = {"Laptop array": micpick.measure(tone(5, 0.02, noise=0.01)),
                   "USB headset": micpick.measure(tone(5, 0.2, noise=0.001)),
                   "Dead input": micpick.measure(np.zeros(80000, dtype=np.float32)),
                   "Clipping mic": micpick.measure(np.clip(tone(5, 3.0), -1, 1))}
        self.assertEqual(micpick.best(results), "USB headset")
        self.assertIsNone(micpick.best({"Dead input": results["Dead input"]}))

    def test_choice_is_saved_and_remembered(self):
        path = Path(tempfile.mkdtemp()) / "mic.json"
        self.assertIsNone(micpick.saved_choice(path))
        micpick.save_choice("USB headset", path)
        self.assertEqual(micpick.saved_choice(path), "USB headset")

    def test_startup_line_names_the_mic(self):
        self.assertIn("USB headset", micpick.startup_report("USB headset", 0.012))


class FakeEmbedder:
    def embed(self, audio):
        return np.array([0.0, 1.0], dtype=np.float32)  # always "not you"


class ShortClips(unittest.TestCase):
    def verifier(self):
        return speakerid.Verifier(FakeEmbedder(), np.array([[1.0, 0.0]], dtype=np.float32), 0.5, log_path=Path(tempfile.mkdtemp()) / "s.csv")

    def test_a_short_yes_is_let_through_but_a_long_wrong_voice_is_not(self):
        v = self.verifier()
        short = 0.3 * np.sin(2 * np.pi * 200 * np.arange(int(0.6 * 16000)) / 16000).astype(np.float32)
        self.assertTrue(v.check(short, "live").ok)
        self.assertFalse(v.check(short, "confirm").ok)  # but a yes/no to a risky question is always judged
        long = 0.3 * np.sin(2 * np.pi * 200 * np.arange(3 * 16000) / 16000).astype(np.float32)
        self.assertFalse(v.check(long, "live").ok)

    def test_log_has_peak_and_clipping_columns(self):
        v = self.verifier()
        v.check(0.3 * np.sin(2 * np.pi * 200 * np.arange(3 * 16000) / 16000).astype(np.float32), "live")
        header = v.log_path.read_text().splitlines()[0]
        self.assertIn("peak", header)
        self.assertIn("clipped_pct", header)


if __name__ == "__main__":
    unittest.main()
