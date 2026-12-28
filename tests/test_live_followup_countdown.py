"""PR 2: the Live follow-up countdown starts when playback REALLY ends (a 20 s answer arrives in ~1 s), restarts when you are heard
speaking, and the model's "end" closes the line."""
import os
import sys
import tempfile
import time
import unittest

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "countdown.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_live as tl  # noqa: E402
from jarvis import config, confirm, live  # noqa: E402

SPEED = 8.0  # fake seconds per real second. WHY not faster: a busy CI machine stalling 0.1 s was worth 2 fake seconds and failed this


class Clock:
    def __init__(self, speed=SPEED):
        self.t0, self.speed = time.monotonic(), speed

    def __call__(self):
        return (time.monotonic() - self.t0) * self.speed

    def real(self, fake):
        return fake / self.speed


class LongPlayer(tl.FakePlayer):
    """Audio plays for 20 fake seconds from the first write."""

    def __init__(self, clock):
        super().__init__()
        self.clock, self.until = clock, 0.0

    def write(self, pcm):
        super().write(pcm)
        self.until = max(self.until, self.clock() + 20) if self.until else self.clock() + 20

    def busy(self):
        return self.clock() < self.until


class Countdown(unittest.TestCase):
    def setUp(self):
        self._saved = (config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS, config.LIVE_FOLLOWUP_SECONDS)
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS, config.LIVE_FOLLOWUP_SECONDS = config.FOLLOWUP_DEFAULT, 1.0, 30.0
        config.GEMINI_API_KEY = config.GEMINI_API_KEY or "fake"
        self.addCleanup(lambda: setattr(config, "FOLLOWUP_SECONDS", self._saved[0]))
        self.addCleanup(lambda: setattr(config, "LIVE_NO_SPEECH_SECONDS", self._saved[1]))
        self.addCleanup(lambda: setattr(config, "LIVE_FOLLOWUP_SECONDS", self._saved[2]))
        self.addCleanup(confirm.set_confirmer, None)

    def run_session(self, scripts, speed=SPEED):
        clock = Clock(speed)
        session = tl.FakeSession(scripts)
        s = live.LiveSession(connect=tl.FakeConnect(session), source_factory=tl.FakeSource, player_factory=lambda: LongPlayer(clock),
                             clock=clock, models=["a"], probe=lambda: True)
        start = time.monotonic()
        n = s.converse(None, say=lambda *_: None)
        return n, (time.monotonic() - start) * speed

    def answer(self, q, a):
        return [tl.msg(server_content=tl.content(input_transcription=tl.said(q))),
                tl.msg(server_content=tl.content(model_turn=tl.audio(), output_transcription=tl.said(a))),
                tl.msg(server_content=tl.content(turn_complete=True))]

    def test_a_20_second_answer_does_not_close_the_line_and_a_follow_up_works(self):
        # turn_complete arrives at ~0 s but the voice plays until 20 s; the follow-up comes 6 s after playback ends (26 s)
        scripts = [self.answer("tell me a story", "Once upon a time.") + [(20 + 6) / SPEED],
                   self.answer("and then?", "The end.")]
        n, fake_seconds = self.run_session(scripts)
        self.assertEqual(n, 2)   # old behaviour: the line closed at 20 s (8 s deadline long past) and the follow-up was lost
        self.assertGreater(fake_seconds, 20 + 24)  # second answer plays to ~46 s, then silence

    def test_line_stays_open_about_30_seconds_after_playback_ends(self):
        n, fake_seconds = self.run_session([self.answer("hi", "Hello.")])
        self.assertEqual(n, 1)
        self.assertGreater(fake_seconds, 20 + 28)   # playback end (20 s) + ~30 s idle
        self.assertLess(fake_seconds, 20 + 45)

    def goodbye(self, words="ight that's it you can go off"):
        call = tl.pytypes.SimpleNamespace(function_calls=[tl.pytypes.SimpleNamespace(name="conversation_control", args={"action": "end"}, id="1")])
        first, sound, last = self.answer(words, "Later, Sam.")
        return [first, tl.msg(tool_call=call), sound, last]

    def test_end_closes_five_seconds_after_the_goodbye_has_played(self):
        n, fake_seconds = self.run_session([self.goodbye()])
        self.assertEqual(n, 1)
        self.assertGreater(fake_seconds, 20 + 4)
        self.assertLess(fake_seconds, 20 + 14)

    def test_speaking_within_those_seconds_carries_on(self):
        # WHY 15 and not 5: 3 s of room was 0.4 real seconds, and a busy CI machine stalled longer. The 5 s are tested just above.
        self.addCleanup(setattr, config, "END_LINGER_SECONDS", config.END_LINGER_SECONDS)
        config.END_LINGER_SECONDS = 15.0
        n, fake_seconds = self.run_session([self.goodbye() + [(20 + 2) / 3.0], self.answer("oh wait, one more thing", "Sure.")], speed=3.0)
        self.assertEqual(n, 2)
        self.assertGreater(fake_seconds, 20 + 28)  # back to the usual listening time

    def test_a_phrase_alone_no_longer_closes_the_line(self):
        n, fake_seconds = self.run_session([self.answer("that's all, that's the one", "Nice find.")])
        self.assertGreater(fake_seconds, 20 + 28)

    def test_end_phrase_detection(self):
        self.assertTrue(live.is_end_phrase("Okay that's all."))
        self.assertTrue(live.is_end_phrase("that is all"))
        self.assertFalse(live.is_end_phrase("what is all of this"))


if __name__ == "__main__":
    unittest.main()
