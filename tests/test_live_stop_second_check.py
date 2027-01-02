"""30 December, 13:50: "Hey Jarvis, stop" did nothing and left no trace. In Live the second check was not connected.

WHAT THIS PROVES: with scripted wake scores and scripted Whisper text, the stop fires or does not. It does NOT prove what the
real wake model scores, or what Whisper writes, under a real video: that needs his PC."""
import contextlib
import io
import time
import unittest

import numpy as np

from jarvis import interrupt, live, main, wordstop
from jarvis.humantest import realuse
from jarvis.bargein import WakeInterrupt
from tests.test_interrupt import wait_for
from tests.test_word_stop import FakeMic, FakeVad, quiet, voiced


class Scores:
    def __init__(self, *scores):
        self.scores = list(scores)

    def __call__(self, chunk):
        return self.scores.pop(0) if self.scores else 0.0


def run(scores, text, spoken="", frames=None):
    """The two stop watchers of a Live conversation, wired as main.live_voice_stop wires them."""
    frames = voiced(60) if frames is None else frames
    hits, out = [], io.StringIO()
    words = wordstop.WordStopWatcher(FakeMic([]), lambda audio: text, hits.append, spoken=lambda: spoken, vad=FakeVad(), enabled=True)
    wake = interrupt.VoiceStopWatcher(FakeMic(frames), WakeInterrupt(Scores(*scores), threshold=0.70, frames=2), hits.append, words=words)
    with contextlib.redirect_stdout(out):
        wake.start()
        wait_for(lambda: hits, 0.5)
        wake.stop()
    return hits, out.getvalue()


class SecondCheck(unittest.TestCase):
    def stops(self, *args, **kw):
        hits, _log = run(*args, **kw)
        self.assertEqual(len(hits), 1)
        self.assertIsNotNone(live.LiveSession._is_answer)  # the reason must count as a stop, not as a call:
        self.assertTrue(live.stopflag.is_stop_phrase(hits[0].partition(": ")[2].strip("'\"")))

    def test_one_strong_block_and_stop(self):
        self.stops((0.86,), "stop")

    def test_the_name_and_stop_under_a_loud_video(self):
        self.stops((0.65, 0.65, 0.65), "and the winner is hey jarvis stop of the whole season")

    def test_the_name_and_stop_under_his_own_voice(self):
        self.stops((0.86,), "the sun is a star Hey Jarvis, stop.", spoken="the sun is a star")

    def test_a_video_that_says_stop_does_not(self):
        hits, log = run((0.3,), "you have to stop")
        self.assertEqual(hits, [])
        self.assertIn("[stop] near miss: wake score 0.30", log)
        self.assertIn("no name heard", log)

    def test_his_own_stop_does_not(self):
        hits, _log = run((0.86,), "the bus stop", spoken="you get off at the bus stop")
        self.assertEqual(hits, [])


class LongTalk(unittest.TestCase):
    """Talk with no pause (a video) and a wake model that heard nothing."""

    def heard(self, text, long_talk=True):
        hits = []
        words = wordstop.WordStopWatcher(FakeMic(voiced(200) + quiet(14)), lambda audio: text, hits.append, vad=FakeVad(),
                                         enabled=True, long_talk=long_talk)
        words.start()
        time.sleep(0.4)
        words.stop()
        return hits, words.asked

    def test_the_name_and_stop_are_found_inside_it(self):
        self.assertEqual(self.heard("so anyway hey jarvis stop and then")[0], ["voice (Whisper heard stop): 'stop'"])

    def test_the_video_alone_never_stops_him(self):
        for text in ("stop right there", "you never stop", "jarvis is a film character"):
            self.assertEqual(self.heard(text)[0], [], text)

    def test_outside_live_long_talk_is_still_dropped(self):
        self.assertEqual(self.heard("hey jarvis stop", long_talk=False), ([], 0))

    def test_inside_other_talk_whisper_is_told_what_to_listen_for(self):
        hits = []
        words = wordstop.WordStopWatcher(FakeMic(voiced(200) + quiet(14)), lambda audio: "today we open the settings", hits.append,
                                         vad=FakeVad(), enabled=True, long_talk=True, told=lambda audio: "hey jarvis stop")
        words.start()
        time.sleep(0.4)
        words.stop()
        self.assertEqual(hits, ["voice (Whisper heard stop): 'stop'"])

    def test_live_is_wired_to_it(self):
        listener = type("L", (), {"wake": type("W", (), {"reset": None})()})()
        stt = type("S", (), {"transcribe": str})()
        both = main.live_voice_stop(listener, stt)(FakeMic([]), print)
        wake, words = both.watchers
        self.assertIs(wake.words, words)
        self.assertTrue(words.long_talk)


class NoisyRealUse(unittest.TestCase):
    def test_your_words_come_on_top_of_the_video(self):
        mixed = realuse.under_video(np.full(16000, 0.1, np.float32), np.full(48000, 0.01, np.float32))
        at = int(realuse.NOISY_LEAD * 16000)
        self.assertEqual((len(mixed), round(float(mixed[0]), 2), round(float(mixed[at]), 2)), (48000, 0.01, 0.11))

    def test_stopping_before_you_spoke_or_late_fails(self):
        for stopped_in, ok in ((None, False), (0.5, False), (2.5, True), (6.0, False)):
            self.assertEqual(realuse.noisy_stopped(realuse.Ctx(stopped_in=stopped_in))[0], ok, stopped_in)


if __name__ == "__main__":
    unittest.main()
