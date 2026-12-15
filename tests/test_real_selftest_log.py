"""(Named to sort after test_commands, which sets env vars before jarvis.config is imported.)
Replays frames from the user's real selftest log of 2026-12-15 through the detector with the DEFAULT settings.
The first PC selftest showed barge-in never firing: "stop" is only 4-5 loud frames, the old rule wanted 8."""
import pathlib
import unittest

from jarvis import bargein

FIXTURE = pathlib.Path(__file__).with_name("barge_log_selftest.txt")


def load():
    sections, name = {}, None
    for line in FIXTURE.read_text().splitlines():
        line = line.strip()
        if line.startswith("[") and line.endswith("]"):
            name = line[1:-1]
            sections[name] = []
        elif line and not line.startswith("#"):
            vad, mic, play = (float(x) for x in line.split())
            sections[name].append((mic, vad, play))
    return sections


def fired_at(frames):
    d = bargein.BargeInDetector()  # defaults: no .env tuning needed
    return [i for i, (mic, vad, play) in enumerate(frames) if d.feed(mic, vad, play)]


class RealSelftestLogTests(unittest.TestCase):
    def test_his_echo_over_four_whole_replies_never_interrupts_him(self):
        frames = load()["echo_replies"]
        self.assertGreater(len(frames), 500)
        self.assertEqual(fired_at(frames), [])

    def test_each_of_your_three_stops_interrupts_him(self):
        for name in ("burst_1", "burst_2", "burst_3"):
            self.assertTrue(fired_at(load()[name]), name)

    def test_the_old_250_ms_rule_really_missed_them(self):
        d = bargein.BargeInDetector(min_ms=250)
        missed = [not any(d.feed(m, v, p) for m, v, p in load()[n]) for n in ("burst_1", "burst_2", "burst_3")]
        self.assertTrue(all(missed))  # keeps this test honest: it fails if the fixture stops reproducing the bug

    def test_the_fix_is_fast_enough(self):
        frames = load()["burst_1"]
        first_loud = next(i for i, (m, v, p) in enumerate(frames) if v >= 0.9 and m > 0.01)
        self.assertLessEqual(fired_at(frames)[0] - first_loud, 6)  # about 190 ms after your first loud frame


if __name__ == "__main__":
    unittest.main()
