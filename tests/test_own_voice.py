"""With headphones your own voice stops him and a quieter video does not (jarvis/echo.py). Made-up frames here;
tests/audio_interrupt.py does the same with recorded speech in CI."""
import unittest

import numpy as np

from jarvis import echo

BLOCK = 2048  # 4 x 32 ms, as the Live microphone hands them over


class Vad:
    def process(self, frame):
        return 0.9 if np.abs(frame).max() > 0.001 else 0.0  # any sound with a voice in it, loud or quiet


def block(level):
    return (np.ones(BLOCK) * level * 32768).astype(np.int16)


class OwnVoiceOnly(unittest.TestCase):
    def talk(self):
        talk = echo.TalkOver(Vad(), canceller=lambda far, near: near)
        talk.headphones = talk.own_only = True
        return talk

    def heard_you(self, talk):
        for _ in range(6):
            talk.feed(block(0.05), False, 8.0)

    def over_him(self, talk, level, blocks):
        sent = [talk.feed(block(level), True, 8.0) for _ in range(blocks)]
        return talk.cut_now, sum(len(s) for s in sent)

    def test_your_voice_stops_him_within_half_a_second(self):
        talk = self.talk()
        self.heard_you(talk)
        cut, sent = self.over_him(talk, 0.04, 4)  # 0.51 s
        self.assertTrue(cut)
        self.assertGreaterEqual(sent, 4)

    def test_a_quiet_video_never_stops_him_and_is_never_sent(self):
        talk = self.talk()
        self.heard_you(talk)
        self.assertEqual(self.over_him(talk, 0.008, 200), (False, 0))

    def test_a_video_heard_while_you_were_quiet_does_not_lower_your_level(self):
        talk = self.talk()
        self.heard_you(talk)
        for _ in range(3):
            talk.feed(block(0.008), False, 8.0)
        self.assertEqual(self.over_him(talk, 0.008, 40), (False, 0))

    def test_before_he_has_heard_you_nothing_can_stop_him(self):
        self.assertEqual(self.over_him(self.talk(), 0.05, 20), (False, 0))


if __name__ == "__main__":
    unittest.main()
