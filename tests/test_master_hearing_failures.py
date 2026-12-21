"""Item 2 of the master plan: the known HUMANTEST failures (short "yes", near-miss wakes, "stop" over loud speakers)."""
import contextlib
import io
import unittest
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (fake Gemini before jarvis.tools is imported)
from jarvis import bargein, config, main, speakerid, stt as stt_module, wordstop


class Lock:
    """Stands in for the speaker lock: answers each clip with the next verdict."""
    def __init__(self, *verdicts):
        self.verdicts = list(verdicts)

    def check(self, audio, where=""):
        return self.verdicts.pop(0)


def short_miss():
    return speakerid.Verdict(False, 0.38, 0.4, "not_you")


class ShortYes(unittest.TestCase):
    def tearDown(self):
        speakerid.reset_for_tests()

    def ask(self, verdicts, texts):
        speakerid.install(Lock(*verdicts))
        stt = mock.Mock()
        stt.transcribe.side_effect = list(texts)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            ok = main.voice_confirmer(lambda *a: np.ones(100, dtype=np.float32), stt, None)("Open notepad?")
        return ok, out.getvalue()

    def test_a_short_yes_that_cannot_be_checked_gets_one_more_try(self):
        ok, out = self.ask([short_miss(), speakerid.Verdict(True, 0.7, 1.4)], ["yes", "yes go ahead please"])
        self.assertTrue(ok)
        self.assertIn("I could not check that", out)

    def test_the_second_answer_must_still_be_your_voice(self):
        ok, _ = self.ask([short_miss(), short_miss()], ["yes", "yes"])
        self.assertFalse(ok)

    def test_an_unchecked_no_is_not_asked_again(self):
        ok, out = self.ask([short_miss()], ["no"])
        self.assertFalse(ok)
        self.assertNotIn("I could not check", out)


class NearMiss(unittest.TestCase):
    def test_wake_checks_do_not_lean_on_the_word_jarvis(self):
        seen = []

        class Model:
            def transcribe(self, audio, **kw):
                seen.append(kw.get("hotwords", ""))
                return iter(()), mock.Mock(duration_after_vad=1.0)

        t = stt_module.Transcriber.__new__(stt_module.Transcriber)
        t._choose_model = lambda: (Model(), 1)
        t.transcribe_plain(np.full(16000, 0.05, dtype=np.float32))
        self.assertNotIn("Jarvis", seen[0])
        self.assertIn("Chrome", seen[0])


class LoudSpeakerStop(unittest.TestCase):
    def test_a_partial_wake_score_is_flagged_for_a_second_opinion(self):
        wi = bargein.WakeInterrupt(lambda chunk: 0.4, threshold=0.7)
        self.assertFalse(wi.feed(np.zeros(1280, dtype=np.float32)))  # not enough to stop him by itself
        self.assertTrue(wi.maybe)

    def test_whisper_confirms_your_jarvis_even_among_his_own_words(self):
        heard = "the moon is the only hey jarvis stop natural satellite of the earth and"
        stops = []
        w = wordstop.WordStopWatcher(None, lambda a: heard, stops.append, spoken=lambda: "The Moon is the only natural satellite", enabled=True)
        self.assertTrue(w.check([np.zeros(512, dtype=np.float32)]))
        self.assertEqual(len(stops), 1)

    def test_his_own_name_never_stops_him(self):
        self.assertIsNone(wordstop.decide_mixed("I am Jarvis", "Hello, I am Jarvis, your assistant."))
        self.assertIsNone(wordstop.decide_mixed("stop the car", ""))


if __name__ == "__main__":
    unittest.main()
