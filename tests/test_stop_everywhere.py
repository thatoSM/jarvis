"""Part 4: stop works in the Whisper, Gemini text and Ollama paths too, including while the model is thinking.
Everything is fake: no mic, keyboard, speaker or network. (Named so it sorts after test_commands, which fakes Gemini.)"""
import os
import tempfile
import threading
import time
import unittest
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "stopall.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["PC_CONTROL"] = "1"

from jarvis import brain as brain_module, cancel, config, main, speakerid, stopflag  # noqa: E402
from jarvis.streaming import Interrupted, SentenceStreamer  # noqa: E402
from jarvis.voiceloop import State, VoiceLoop  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        stopflag.begin_task()

    def tearDown(self):
        stopflag.clear()
        stopflag.begin_task()


class CancelRun(Base):
    def test_returns_the_value_and_reraises_errors(self):
        self.assertEqual(cancel.run(lambda: 7), 7)
        with self.assertRaises(ZeroDivisionError):
            cancel.run(lambda: 1 / 0)

    def test_a_stop_ends_the_wait_at_once_even_though_the_call_is_still_blocked(self):
        release = threading.Event()
        threading.Timer(0.15, lambda: stopflag.request_stop("Esc twice")).start()
        t0 = time.monotonic()
        with self.assertRaises(cancel.Stopped):
            cancel.run(lambda: release.wait(5))
        self.assertLess(time.monotonic() - t0, 0.5)
        release.set()

    def test_the_abandoned_thread_stays_cancelled_after_the_flag_is_cleared(self):
        seen, release = [], threading.Event()

        def work():
            release.wait(5)
            seen.append(stopflag.refusal(sleep=lambda s: None))
        threading.Timer(0.1, lambda: stopflag.request_stop("voice")).start()
        with self.assertRaises(cancel.Stopped):
            cancel.run(work)
        stopflag.clear()  # the loop clears it for the next request...
        release.set()
        time.sleep(0.2)
        self.assertTrue(seen and seen[0].startswith("CANCELLED"))  # ...but the old thread's next PC action is still refused

    def test_the_waiting_thread_is_not_cancelled_by_its_own_stop(self):
        stopflag.begin_task()  # tests do this in the main thread; the real loop thread never does
        threading.Timer(0.05, lambda: stopflag.request_stop("voice")).start()
        with self.assertRaises(cancel.Stopped):
            cancel.run(lambda: threading.Event().wait(2))
        stopflag.clear()
        self.assertFalse(stopflag.cancelled())

    def test_idle_stop_is_ignored_so_it_cannot_cancel_the_next_request(self):
        self.assertFalse(stopflag.request_stop_if_busy("Esc twice"))
        self.assertFalse(stopflag.is_stopped())
        with stopflag.busy():
            self.assertTrue(stopflag.request_stop_if_busy("Esc twice"))
        self.assertTrue(stopflag.is_stopped())
        with stopflag.busy():  # the next request starts clean
            self.assertFalse(stopflag.is_stopped())


class Streaming(Base):
    def test_a_cancelled_stream_stops_writing(self):
        got = []
        s = SentenceStreamer(got.append)
        s.feed("One. ")
        stopflag.request_stop("Esc twice")
        with self.assertRaises(Interrupted):
            s.feed("Two. ")


class FakeSpeaker:
    def __init__(self):
        self.spoken, self.interrupted = [], 0

    def speak(self, t):
        self.spoken.append(t)

    def speak_part(self, t):
        self.spoken.append(t)

    def wait(self):
        pass

    def interrupt(self):
        self.interrupted += 1

    def played_text(self):
        return ""

    def first_speech_seconds(self):
        return 0.0


class SlowBrain:
    """Stands in for any backend: a model call that takes a long time and then answers."""

    def __init__(self):
        self.release = threading.Event()
        self.marked = []
        self.finished = threading.Event()

    def ask(self, text, on_sentence=None):
        self.release.wait(5)
        if stopflag.cancelled():
            raise Interrupted()
        self.finished.set()
        return "late answer"

    def mark_interrupted(self, user_text, heard):
        self.marked.append((user_text, heard))


class ReplyStop(Base):
    def test_esc_twice_while_the_model_is_thinking_returns_at_once_and_stays_silent(self):
        brain, speaker = SlowBrain(), FakeSpeaker()
        handler = main.make_stop_handler(speaker)
        threading.Timer(0.15, lambda: handler("Esc twice")).start()
        t0 = time.monotonic()
        with mock.patch.object(main, "announce_mode"):
            result = main.reply(brain, "tell me a story", speaker)
        took = time.monotonic() - t0
        brain.release.set()
        self.assertIsNone(result)
        self.assertLess(took, 1.0)  # not the 5 s the model would have taken
        self.assertEqual(speaker.spoken, [])  # the late answer is never spoken
        self.assertGreaterEqual(speaker.interrupted, 1)
        self.assertEqual(brain.marked[0][0], "tell me a story")
        self.assertTrue(stopflag.is_stopped())  # the loop reads this to know it was a stop (and clears it)

    def test_without_a_stop_the_answer_is_spoken_as_before(self):
        class Quick(SlowBrain):
            def ask(self, text, on_sentence=None):
                return "hello"
        speaker = FakeSpeaker()
        with mock.patch.object(main, "announce_mode"):
            self.assertEqual(main.reply(Quick(), "hi", speaker), "hello")
        self.assertEqual(speaker.spoken, ["hello"])

    def test_barge_in_while_thinking_also_ends_the_wait(self):
        brain, speaker = SlowBrain(), FakeSpeaker()
        barge = mock.Mock(interrupted=False, stop_seconds=0.1, last_trigger=None)
        barge.start.side_effect = lambda sp: threading.Timer(0.15, lambda: setattr(barge, "interrupted", True)).start()
        t0 = time.monotonic()
        with mock.patch.object(main, "announce_mode"):
            result = main.reply(brain, "tell me a story", speaker, barge=barge)
        brain.release.set()
        self.assertIsNone(result)
        self.assertLess(time.monotonic() - t0, 1.0)


class BrainSaves(Base):
    def test_an_answer_that_arrives_after_a_stop_is_not_saved_or_returned(self):
        class Late:
            name = "gemini"

            def ask(self, text, on_sentence=None, timings=None):
                stopflag.request_stop("Esc twice")  # the stop lands while the model is still working
                return "too late"

            def load_history(self):
                pass
        b = object.__new__(brain_module.Brain)
        b.backends, b.active, b._down, b.clock = [Late()], "gemini", {}, time.monotonic
        b.notice, b.probe, b.timings = (lambda *_a: None), None, {}
        with mock.patch.object(brain_module.memory, "save_message") as save, self.assertRaises(Interrupted):
            b.ask("hi", on_sentence=lambda s: None)
        save.assert_not_called()

    def test_no_second_backend_is_tried_after_a_stop(self):
        class Fails:
            name = "gemini"

            def ask(self, text, on_sentence=None, timings=None):
                stopflag.request_stop("Esc twice")
                raise RuntimeError("boom")

            def load_history(self):
                pass

        class Other:
            name = "ollama"
            called = False

            def ask(self, text, on_sentence=None, timings=None):
                Other.called = True
                return "x"

            def load_history(self):
                pass
        b = object.__new__(brain_module.Brain)
        b.backends, b.active, b._down, b.clock = [Fails(), Other()], "gemini", {}, time.monotonic
        b.notice, b.probe, b.timings = (lambda *_a: None), None, {}
        with mock.patch.object(brain_module.memory, "save_message"), self.assertRaises(Interrupted):
            b.ask("hi", on_sentence=lambda s: None)
        self.assertFalse(Other.called)


class FakeListener:
    def __init__(self):
        self.audio = (np.ones(8000) * 0.1).astype(np.float32)

    def record_request(self, prefix=(), backchannel=None, **kw):
        return self.audio


class WhisperStop(Base):
    def loop(self, stt):
        loop = VoiceLoop(None, None, FakeListener(), stt, None, sleep=lambda s: None, say=lambda m: None)
        loop._enter(State.LISTENING, "test")
        return loop

    def test_esc_twice_during_transcription_ends_it_and_goes_back_to_idle(self):
        release = threading.Event()

        class SlowStt:
            def transcribe(self, audio):
                release.wait(5)
                return "never used"
        loop = self.loop(SlowStt())
        threading.Timer(0.15, lambda: stopflag.request_stop_if_busy("Esc twice")).start()
        t0 = time.monotonic()
        with mock.patch.object(speakerid, "current", return_value=None):
            loop._record_and_answer()
        release.set()
        self.assertLess(time.monotonic() - t0, 1.0)
        self.assertIs(loop.state, State.IDLE)
        self.assertFalse(stopflag.is_stopped())  # cleared for the next request

    def test_hey_jarvis_during_transcription_goes_to_listening(self):
        release = threading.Event()

        class SlowStt:
            def transcribe(self, audio):
                release.wait(5)
                return ""
        started = []

        class Watcher:
            def __init__(self, on_stop):
                self.on_stop = on_stop

            def start(self):
                started.append(1)
                threading.Timer(0.1, lambda: self.on_stop("voice: hey jarvis")).start()

            def stop(self):
                started.append("stopped")
        loop = VoiceLoop(None, None, FakeListener(), SlowStt(), None, sleep=lambda s: None, say=lambda m: None, stop_watcher=Watcher)
        loop._enter(State.LISTENING, "test")
        with mock.patch.object(speakerid, "current", return_value=None):
            loop._record_and_answer()
        release.set()
        self.assertIs(loop.state, State.LISTENING)
        self.assertEqual(started, [1, "stopped"])

    def test_a_spoken_stop_command_is_never_sent_to_the_model(self):
        class Stt:
            def transcribe(self, audio):
                return "hey jarvis stop"
        brain = mock.Mock()
        loop = VoiceLoop(brain, None, FakeListener(), Stt(), lambda *a: self.fail("reached the model"), sleep=lambda s: None, say=lambda m: None)
        loop._enter(State.LISTENING, "test")
        with mock.patch.object(speakerid, "current", return_value=None):
            loop._record_and_answer()
        self.assertIs(loop.state, State.IDLE)


if __name__ == "__main__":
    unittest.main()
