"""The "other 1.97 s" in the latency line: live captions waited (up to 3 s) for an unfinished tiny.en run before the real
Whisper started, and no stage counted that wait. Now it is skipped when the real Whisper is on the GPU, and timed anyway."""
import os
import tempfile
import threading
import time
import unittest

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "unacc.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"

from jarvis import captions, latency  # noqa: E402
from tests import test_live_captions as live_captions  # noqa: E402  (module import: its tests are not run twice)


class CaptionStopWait(unittest.TestCase):
    def hub(self, on_cpu):
        """A Captions hub whose live-words thread is stuck in a 1.5 s tiny.en run when you stop talking."""
        release = threading.Event()
        hub = captions.Captions(model=captions.CaptionModel(), enabled=lambda: True)
        hub.partials = captions.PartialCaptioner(live_captions.PartialTests.Mic(0, 100000), lambda audio: (release.wait(1.5), [])[1],
                                                 lambda words: None, every=0.0, min_level=0.003)
        hub.shares_cpu = lambda: on_cpu
        hub.listening()
        time.sleep(0.2)  # the thread is now inside the slow transcription
        return hub, release

    def test_gpu_whisper_does_not_wait_for_the_live_words(self):
        hub, release = self.hub(on_cpu=False)
        start = time.perf_counter()
        hub.stopped_listening()
        waited = time.perf_counter() - start
        release.set()
        self.assertLess(waited, 0.3)  # before the fix: about 1.3 s here (up to 3 s with a real tiny.en)

    def test_cpu_whisper_still_waits_so_the_two_do_not_fight(self):
        hub, release = self.hub(on_cpu=True)
        start = time.perf_counter()
        hub.stopped_listening()
        waited = time.perf_counter() - start
        release.set()
        self.assertGreater(waited, 1.0)


class LineNamesTheStages(unittest.TestCase):
    def test_speaker_check_and_captions_are_in_the_line_not_in_other(self):
        turn = latency.Turn()
        turn.backend, turn.endpoint = "gemini", 0.8
        turn.mark("vad_end", 10.0)
        turn.set("speaker_check", 0.25)
        turn.set("to_thinking", 1.5)
        turn.set("transcribe", 0.6)
        turn.set("llm_first_sentence", 0.4)
        turn.set("first_speech", 0.2)
        turn.mark("first_audio", 10.0 + 0.25 + 1.5 + 0.6 + 0.4 + 0.2)
        turn.derive()
        line = turn.stage_line()
        self.assertIn("speaker check 0.25", line)
        self.assertIn("captions/mic 1.50", line)
        self.assertNotIn("other", line)


if __name__ == "__main__":
    unittest.main()
