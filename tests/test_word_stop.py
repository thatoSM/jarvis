"""Part 5: the Whisper backup for stopping him by voice, and the corrected barge-in line. No mic, Whisper or speaker."""
import os
import tempfile
import threading
import time
import unittest

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "wordstop.db")

from jarvis import bargein, config, main, wordstop  # noqa: E402
from tests.test_interrupt import FakeSpeaker, FakeStream, wait_for  # noqa: E402


class Decide(unittest.TestCase):
    def test_stop_commands_and_the_wake_word_stop_him(self):
        for text in ("stop", "Stop.", "hey jarvis", "Jarvis!", "hey jarvis stop", "never mind", "Jarvis, cancel that"):
            self.assertIsNotNone(wordstop.decide(text, "the sun is a star"), text)

    def test_ordinary_speech_does_not(self):
        for text in ("what time is it", "", "the weather in Springfield is nice and warm today I think", "stopwatch"):
            self.assertIsNone(wordstop.decide(text, ""), text)

    def test_his_own_words_do_not(self):
        spoken = "Hello, I'm Jarvis, your assistant. The next bus stop is near."
        self.assertIsNone(wordstop.decide("I'm Jarvis", spoken))
        self.assertIsNone(wordstop.decide("Jarvis", spoken))
        self.assertIsNone(wordstop.decide("stop", spoken))  # known cost: "stop" inside his last 15 words is taken for his own voice

    def test_only_his_latest_words_count_as_his_own(self):
        spoken = "I'm Jarvis. " + "word " * 30
        self.assertIsNotNone(wordstop.decide("Jarvis", spoken))  # he said it a long time ago: this is you


class FakeMic:
    def __init__(self, frames):
        self.frames = frames

    def listen(self, dtype):
        return FakeStream(self.frames)


class FakeVad:
    def reset(self):
        pass

    def process(self, frame):
        return 0.95 if float(np.abs(frame).mean()) > 0.05 else 0.0


def voiced(n):
    return [np.full(512, 0.3, dtype=np.float32) for _ in range(n)]


def quiet(n):
    return [np.zeros(512, dtype=np.float32) for _ in range(n)]


class Watcher(unittest.TestCase):
    def watcher(self, frames, text, spoken="", hits=None):
        heard = []
        w = wordstop.WordStopWatcher(FakeMic(frames), lambda audio: (heard.append(len(audio)), text)[1],
                                     lambda reason: (hits if hits is not None else []).append(reason), spoken=lambda: spoken,
                                     vad=FakeVad(), enabled=True)
        w.heard = heard
        return w

    def test_a_short_phrase_heard_as_stop_fires_once(self):
        hits = []
        w = self.watcher(quiet(5) + voiced(12) + quiet(14) + voiced(12) + quiet(14), "stop", hits=hits)
        w.start()
        self.assertTrue(wait_for(lambda: hits))
        time.sleep(0.2)
        w.stop()
        self.assertEqual(len(hits), 1)  # the second "stop" is inside the cooldown
        self.assertIn("stop", hits[0])

    def test_long_talk_never_reaches_whisper(self):
        w = self.watcher(voiced(120) + quiet(14), "stop")
        w.start()
        time.sleep(0.5)
        w.stop()
        self.assertEqual(w.asked, 0)
        self.assertEqual(w.fired, 0)

    def test_a_click_is_too_short(self):
        w = self.watcher(voiced(3) + quiet(14), "stop")
        w.start()
        time.sleep(0.3)
        w.stop()
        self.assertEqual(w.asked, 0)

    def test_his_own_short_phrase_goes_to_whisper_but_does_not_stop_him(self):
        hits = []
        w = self.watcher(voiced(12) + quiet(14), "Jarvis", spoken="Yes, I am Jarvis", hits=hits)
        w.start()
        self.assertTrue(wait_for(lambda: w.asked == 1))
        w.stop()
        self.assertEqual(hits, [])

    def test_off_switch(self):
        w = wordstop.WordStopWatcher(FakeMic(voiced(12) + quiet(14)), lambda a: "stop", lambda r: self.fail("fired"), vad=FakeVad(), enabled=False)
        w.start()
        time.sleep(0.2)
        w.stop()
        self.assertEqual(w.asked, 0)


class BargeWithWords(unittest.TestCase):
    def test_a_word_hit_interrupts_him_like_the_wake_word(self):
        speaker = FakeSpeaker()

        class FakeWords:
            def __init__(self, on_stop):
                self.on_stop = on_stop

            def start(self):
                threading.Timer(0.1, lambda: self.on_stop("voice (Whisper heard stop): 'stop'")).start()

            def stop(self):
                pass
        barge = bargein.MicBarge(vad=None, open_stream=lambda: FakeStream([]), mode="wake")
        barge.word_stop_factory = lambda on_stop, spoken: FakeWords(on_stop)
        barge.start(speaker)
        self.assertTrue(wait_for(lambda: barge.interrupted))
        barge.stop()
        self.assertEqual(barge.last_trigger["kind"], "words")
        self.assertIsNotNone(speaker.interrupted_at)

    def test_the_startup_line_no_longer_says_talking_over_him_works(self):
        import inspect
        src = inspect.getsource(main.wake_loop)
        self.assertNotIn("talk over Jarvis to stop him", src)
        self.assertIn("Esc twice", src)

    def test_live_gets_both_detectors_and_the_boost_lifts_a_quiet_phrase(self):
        class Listener:
            wake = type("W", (), {"predict": staticmethod(lambda c: {"hey_jarvis": 0.0}), "reset": staticmethod(lambda: None)})()

            def _boost(self, block, speech=True):
                return np.clip(block.astype(np.int32) * 10, -32768, 32767).astype(np.int16)

        class Stt:
            def transcribe(self, audio):
                return "stop"
        live = type("L", (), {"spoken_now": staticmethod(lambda: "x")})()
        made = main.live_voice_stop(Listener(), Stt(), live)(FakeMic([]), lambda r: None)
        self.assertEqual(len(made.watchers), 2)
        word = made.watchers[1]
        out = word.boost(np.full(100, 0.01, dtype=np.float32))
        self.assertAlmostEqual(float(out[0]), 0.1, places=2)
        config_before = config.WORD_STOP
        config.WORD_STOP = False
        try:
            self.assertEqual(len(main.live_voice_stop(Listener(), Stt(), live)(FakeMic([]), lambda r: None).watchers), 1)
        finally:
            config.WORD_STOP = config_before

    def test_config_switch_exists_and_defaults_on(self):
        self.assertTrue(config.WORD_STOP)


if __name__ == "__main__":
    unittest.main()
