"""PR 3: Live's own transcripts feed the subtitle bar, in time with the voice, and a stop clears them."""
import os
import sys
import tempfile
import time
import unittest

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "subs.db")
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_live as tl  # noqa: E402
from jarvis import config, confirm, live, stopflag  # noqa: E402

SPEED = 4.0
TWO_SECONDS = b"\1\0" * 48000  # 2 s of 24 kHz 16-bit audio


class Clock:
    def __init__(self):
        self.t0 = time.monotonic()

    def __call__(self):
        return (time.monotonic() - self.t0) * SPEED


class TimedPlayer(tl.FakePlayer):
    """Plays what it is given in real (fake-clock) time: 2 s per chunk, one after the other."""

    def __init__(self, clock):
        super().__init__()
        self.clock, self.until = clock, 0.0

    def write(self, pcm):
        super().write(pcm)
        self.until = max(self.until, self.clock()) + len(pcm) / 48000.0

    def busy(self):
        return self.clock() < self.until


class FakeCaptions:
    def __init__(self, clock):
        self.clock, self.heard, self.reply, self.cleared = clock, [], [], []

    def live_heard(self, text, final=False):
        self.heard.append((self.clock(), text, final))

    def live_reply(self, text, seconds=0.0, full=False):
        self.reply.append((self.clock(), text))

    def clear(self):
        self.cleared.append(self.clock())


class Subtitles(unittest.TestCase):
    def setUp(self):
        self._saved = (config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS)
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS = 0.5, 1.0
        config.GEMINI_API_KEY = config.GEMINI_API_KEY or "fake"
        self.addCleanup(lambda: setattr(config, "FOLLOWUP_SECONDS", self._saved[0]))
        self.addCleanup(lambda: setattr(config, "LIVE_NO_SPEECH_SECONDS", self._saved[1]))
        self.addCleanup(confirm.set_confirmer, None)
        self.addCleanup(stopflag.clear)
        stopflag.clear()

    def session(self, scripts, on_player=None):
        clock = Clock()
        s = live.LiveSession(connect=tl.FakeConnect(tl.FakeSession(scripts)), source_factory=tl.FakeSource, player_factory=lambda: TimedPlayer(clock),
                             clock=clock, models=["a"], probe=lambda: True)
        s.captions = FakeCaptions(clock)
        return s, clock

    def test_your_words_arrive_as_they_are_transcribed(self):
        s, _ = self.session([[tl.msg(server_content=tl.content(input_transcription=tl.said("what is "))),
                              tl.msg(server_content=tl.content(input_transcription=tl.said("the time"))),
                              tl.msg(server_content=tl.content(turn_complete=True))]])
        s.converse(None, say=lambda *_: None)
        self.assertEqual([t for _c, t, _f in s.captions.heard], ["what is ", "what is the time"])

    def test_his_words_wait_for_his_voice(self):
        # Google sends the text of the 2nd sentence immediately after its audio, but that audio plays 2 s later
        script = [tl.msg(server_content=tl.content(model_turn=tl.audio(TWO_SECONDS), output_transcription=tl.said("First sentence. "))),
                  tl.msg(server_content=tl.content(model_turn=tl.audio(TWO_SECONDS), output_transcription=tl.said("Second sentence."))),
                  tl.msg(server_content=tl.content(turn_complete=True))]
        s, clock = self.session([script])
        s.converse(None, say=lambda *_: None)
        shown = s.captions.reply
        self.assertEqual(shown[0][1].strip(), "First sentence.")
        second = [t for t, text in shown if "Second" in text][0]
        self.assertGreaterEqual(second - shown[0][0], 1.5)  # about 2 fake seconds later, when its audio starts

    def test_a_stop_clears_the_bar_and_drops_waiting_words(self):
        script = [tl.msg(server_content=tl.content(model_turn=tl.audio(TWO_SECONDS), output_transcription=tl.said("Long answer. "))),
                  tl.msg(server_content=tl.content(model_turn=tl.audio(TWO_SECONDS), output_transcription=tl.said("More words."))),
                  0.4, tl.msg(server_content=tl.content(turn_complete=True))]
        s, clock = self.session([script])
        import threading
        threading.Timer(0.15, lambda: stopflag.request_stop("test", clock())).start()
        s.converse(None, say=lambda *_: None)
        self.assertTrue(s.captions.cleared)
        self.assertFalse([1 for _t, text in s.captions.reply if "More words" in text])


class BarModel(unittest.TestCase):
    def test_growing_live_reply_and_your_words_show_and_clear(self):
        from jarvis import captions
        t = [0.0]
        cap = captions.Captions(model=captions.CaptionModel(clock=lambda: t[0]), enabled=lambda: True)
        cap.live_heard("what is the time", final=False)
        self.assertEqual(captions.plain(cap.model.view()), ["what is the time"])
        cap.live_reply("It is two. Almost", 1.0)
        cap.live_reply("It is two. Almost three.", 1.0)
        self.assertEqual(captions.plain(cap.model.view()), ["It is two. Almost three."])
        cap.clear()
        self.assertEqual(captions.plain(cap.model.view()), [])


if __name__ == "__main__":
    unittest.main()
