"""26 Dec evening and 27 Dec 08:07: the mic boost kept sitting at 16x and "hey jarvis" then scored under 0.50."""
import unittest

import numpy as np

from jarvis.gain import AutoGain

BLOCK = 1280  # 80 ms


def block(peak, seed=0):
    x = np.random.default_rng(seed).uniform(-1.0, 1.0, BLOCK)
    x[0] = 1.0  # the peak is exactly `peak`
    return (x * peak).astype(np.int16)


def feed(gain, peak, seconds, learn=None):
    for i in range(int(seconds / 0.08)):
        gain.apply(block(peak, i), learn)
    return gain.gain


class BoostStaysSane(unittest.TestCase):
    def test_a_quiet_room_never_reaches_16x(self):
        gain = AutoGain()
        for learn in (False, None):
            gain.reset()
            self.assertLessEqual(feed(gain, 60, 600, learn), 8.0)

    def test_the_level_is_held_through_a_pause(self):
        gain = AutoGain()
        feed(gain, 60, 1, False)
        spoken = feed(gain, 1500, 1, True)  # your voice: 8x
        self.assertAlmostEqual(spoken, 8.0, places=1)
        self.assertLess(feed(gain, 60, 30, False), 9.0)  # the old code was at 16x here

    def test_a_loud_thing_that_is_not_you_drifts_back(self):
        gain = AutoGain()
        feed(gain, 20000, 1, True)
        self.assertEqual(gain.gain, 1.0)
        self.assertGreater(feed(gain, 60, 600, False), 7.0)

    def test_a_loud_block_is_never_clipped(self):
        gain = AutoGain()
        feed(gain, 900, 2, True)  # a quiet voice: a big boost
        out = gain.apply(block(9000), False)
        self.assertLessEqual(int(np.abs(out.astype(np.int32)).max()), 12000)
        self.assertGreater(gain.gain, 10.0)  # and the boost for your voice is kept

    def test_without_a_voice_detector_hiss_is_not_learned(self):
        gain = AutoGain()
        feed(gain, 100, 2)
        self.assertEqual(gain.level, 0.0)
        gain.apply(block(2000))
        self.assertEqual(gain.level, 2000.0)


if __name__ == "__main__":
    unittest.main()
