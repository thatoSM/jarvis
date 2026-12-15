"""(Named to sort after test_commands, which sets env vars before jarvis.config is imported.)
Replays frames from a real PC log (tests/barge_log_fixture.txt) through the detector."""
import os
import unittest

from jarvis import bargein

FIXTURE = os.path.join(os.path.dirname(__file__), "barge_log_fixture.txt")


def load():
    sections, name = {}, None
    for line in open(FIXTURE):
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            sections[name] = []
        elif line and not line.startswith("#"):
            sections[name].append(tuple(float(x) for x in line.split()))
    return sections


def detector():
    # the user's real settings from the log: margin 1.5, vad 0.6 (min level and 250 ms are the defaults)
    return bargein.BargeInDetector(vad_threshold=0.6, min_ms=250, echo_margin=1.5, min_level=0.003)


class RealLogTests(unittest.TestCase):
    def test_his_echo_alone_never_triggers(self):
        d = detector()
        self.assertFalse(any(d.feed(mic, vad, play) for vad, mic, play in load()["echo_only"]))

    def test_you_talking_over_him_triggers_within_a_dozen_frames_of_speaking(self):
        d, log = detector(), load()
        frames = log["echo_only"] + log["user_talks"]
        fired = [i for i, (vad, mic, play) in enumerate(frames) if d.feed(mic, vad, play)]
        self.assertTrue(fired)
        self.assertGreaterEqual(fired[0], len(log["echo_only"]))  # not during the echo
        self.assertLessEqual(fired[0] - len(log["echo_only"]), 20)  # first words ~frame 4 of the user stretch: under 640 ms


class DipTests(unittest.TestCase):
    def test_a_short_dip_does_not_reset_the_count(self):
        d = detector()
        for _ in range(10):
            d.feed(0.001, 0.0, 0.0)
        loud = lambda: d.feed(0.01, 0.95, 0.0)
        out = [loud() for _ in range(5)] + [d.feed(0.001, 0.95, 0.0)] + [loud() for _ in range(3)]
        self.assertTrue(out[-1])  # 8 voiced frames within 9, with one quiet frame in the middle

    def test_a_long_gap_does_forget(self):
        d = detector()
        for _ in range(6):
            d.feed(0.01, 0.95, 0.0)
        for _ in range(20):
            d.feed(0.001, 0.0, 0.0)
        self.assertEqual(d.run, 0)


if __name__ == "__main__":
    unittest.main()
