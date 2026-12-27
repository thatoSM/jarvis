"""Google hears the microphone as it is; the lift (8x until he has heard you) is for this PC's own ears. One Live model from start to end."""
import unittest

import numpy as np

import test_commands  # noqa: F401  (installs the offline fakes)
from jarvis import live, speakerid


class Mic:
    def __init__(self, level):
        self.block = np.full((512, 1), level, dtype=np.int16)
        self.left = 8

    def listen(self, _dtype):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, _n):
        self.left -= 1
        if self.left < 0:
            raise RuntimeError("the end")
        return self.block, False


class RawSound(unittest.TestCase):
    def test_the_source_gives_both(self):
        got = []
        live.MicSource(Mic(200))._run(lambda loud, raw: got.append((np.frombuffer(loud, np.int16)[0], np.frombuffer(raw, np.int16)[0])))
        self.assertEqual({raw for _loud, raw in got}, {200})
        self.assertTrue(all(loud == 1600 for loud, _raw in got), got)

    def test_the_speaker_lock_judges_the_lifted_sound_and_sends_the_real_one(self):
        class Yes:
            def check(self, audio, _where):
                self.heard = float(np.abs(audio).max())
                return type("Who", (), {"ok": True, "reason": "", "score": 0.9})()
        lock, now = Yes(), [0.0]
        gate = speakerid.StreamGate(lock, clock=lambda: now[0])
        loud, raw = np.full(2048, 6400, np.int16).tobytes(), np.full(2048, 400, np.int16).tobytes()
        sent = []
        for _ in range(12):
            now[0] += 0.128
            sent += gate.feed(loud, raw)
        self.assertAlmostEqual(lock.heard, 6400 / 32768, 3)
        self.assertEqual({np.frombuffer(plain, np.int16)[0] for _loud, plain in sent}, {400})

    def test_a_blocked_voice_is_silent_in_both(self):
        self.assertEqual(speakerid._silent((b"\1\2", b"\3\4")), (b"\0\0", b"\0\0"))


if __name__ == "__main__":
    unittest.main()
