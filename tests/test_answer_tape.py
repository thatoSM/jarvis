"""The first "yes": one microphone stream from before the question to the end of your answer (jarvis/answer.py).
Here the frames and the voice detector are made up; tests/audio_interrupt.py does it with recorded speech in CI."""
import unittest

import numpy as np

from jarvis import answer, bargein, confirm

QUIET, VOICE = np.zeros(512, np.float32), np.full(512, 0.05, np.float32)


class Vad:
    def reset(self):
        pass

    def process(self, frame):
        return 0.9 if np.abs(frame).max() > 0.01 else 0.0


class Speaker:
    def __init__(self, seconds):
        self.left, self.said, self.stopped = 0, False, False
        self.frames = int(seconds / answer.STEP)

    def say(self):
        self.said, self.left = True, self.frames

    def is_speaking(self):
        return self.left > 0

    def playback_rms(self):
        return 0.0

    def interrupt(self):
        self.stopped, self.left = True, 0


class Stream:
    """Your word is `word` frames long and starts `at` seconds after the question began."""

    def __init__(self, speaker, at, word=9):
        self.speaker, self.at, self.word, self.n = speaker, int(at / answer.STEP), word, 0

    def read(self, n):
        frame = VOICE if self.at <= self.n < self.at + self.word else QUIET
        self.n += 1
        self.speaker.left = max(0, self.speaker.left - 1)
        return frame.reshape(-1, 1), False


class FirstYesIsHeard(unittest.TestCase):
    def hear(self, at, word=9, headphones=True):
        speaker = Speaker(2.0)
        stream = Stream(speaker, at, word)
        frames, over = answer.record(stream, speaker, Vad(), speaker.say, headphones)
        return sum(f.max() > 0.01 for f in frames), over, stream.n * answer.STEP

    def test_whole_word_kept_during_at_the_end_and_after_the_question(self):
        for at in (0.0, 0.5, 1.2, 1.8, 1.9, 1.97, 2.0, 2.05, 2.5, 5.0, 8.0):
            voiced, _over, ended = self.hear(at)
            self.assertEqual(voiced, 9, at)
            self.assertLess(ended, at + 9 * answer.STEP + 1.0, at)  # decided within a second of your last sound

    def test_a_very_short_word_counts_and_silence_gives_nothing(self):
        self.assertEqual(self.hear(2.5, word=3)[0], 3)
        self.assertEqual(self.hear(99.0)[:2], (0, False))

    def test_answering_over_the_question_stops_it(self):
        self.assertTrue(self.hear(0.5)[1])


class SesothoAndAfrikaans(unittest.TestCase):
    def test_yes_and_no(self):
        for word in ("Ee.", "Eya", "Ja", "Ja, please"):
            self.assertTrue(confirm.is_yes(word), word)
        for word in ("Nee", "Che", "Tjhe", "Aowa"):
            self.assertTrue(confirm.says_no(word), word)


if __name__ == "__main__":
    unittest.main()
