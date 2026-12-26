"""Follow-up window and "two voices" fixes, all with fakes: no mic, speakers, GPU or network.
(Named to sort after test_commands, which swaps in a fake Gemini library before jarvis.brain loads.)"""
import contextlib
import io
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "followup.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"
for name in ("sounddevice", "piper_tts"):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)
sys.modules["piper_tts"].__dict__.setdefault("PiperVoice", object)

import pathlib

from jarvis import bargein, config, confirm, conversation, followup, latency, main, tts  # noqa: E402


class HelperTests(unittest.TestCase):
    def test_a_finished_job_does_not_end_the_conversation(self):
        confirm.begin_turn("open notepad")
        self.addCleanup(confirm.end_turn)
        confirm.current().record("open_app", {"name": "notepad"}, "Opened notepad.")
        self.assertIn("NOT ENDED", conversation.end_conversation())
        self.assertFalse(conversation.take_ended())

    def test_his_own_tail_is_an_echo(self):
        said = "It is three forty five in the afternoon, sir."
        self.assertTrue(followup.looks_like_echo("in the afternoon sir", said))
        self.assertFalse(followup.looks_like_echo("what about tomorrow", said))
        self.assertFalse(followup.looks_like_echo("yes", said))  # one word is never judged an echo


class WakeLoopFollowUpTests(unittest.TestCase):
    def run_loop(self, requests, answers, followup_seconds=8.0):
        """requests: what stt returns per recording ('' = heard nothing). Returns the event list and printed text."""
        events, requests, answers = [], list(requests), list(answers)

        class Listener:
            def wait_for_wake_word(self):
                events.append("wake")
                if not requests:
                    raise KeyboardInterrupt

            def record_request(self, prefix=(), backchannel=None, no_speech_timeout=None):
                events.append(f"record(timeout={no_speech_timeout})")
                if requests and requests[0] is None:
                    requests.pop(0)  # you said nothing
                    return np.zeros(0, dtype=np.float32)
                return np.ones(1600, dtype=np.float32)

        class Stt:
            device = "cpu"

            def transcribe(self, audio):
                return requests.pop(0)

        def fake_reply(brain, text, *a, **k):
            events.append(f"reply({text})")
            answer = answers.pop(0)
            return answer() if callable(answer) else answer

        out = io.StringIO()
        with mock.patch.dict(sys.modules, {"jarvis.wake": types.SimpleNamespace(WakeListener=Listener),
                                           "jarvis.stt": types.SimpleNamespace(Transcriber=Stt)}), \
                mock.patch.object(main, "reply", side_effect=fake_reply), \
                mock.patch.object(config, "FOLLOWUP_SECONDS", followup_seconds), \
                mock.patch.object(config, "FOLLOWUP_SETTLE", 0), \
                contextlib.redirect_stdout(out):
            main.wake_loop(types.SimpleNamespace(), types.SimpleNamespace(cues=None))
        return events, out.getvalue()

    def test_second_question_needs_no_wake_word(self):
        # None = nothing recorded: the follow-up window runs out
        events, printed = self.run_loop(["what time is it", "and tomorrow", None], ["It is three.", "Same time."])
        self.assertEqual(events, ["wake", "record(timeout=None)", "reply(what time is it)",
                                  "record(timeout=8.0)", "reply(and tomorrow)",
                                  "record(timeout=8.0)", "wake"])
        self.assertIn("[state] follow-up window open for 8s", printed)
        self.assertIn("[state] follow-up window closed: silence", printed)

    def test_after_a_goodbye_the_window_is_only_a_moment_and_you_can_still_carry_on(self):
        def goodbye():
            conversation.end_conversation()  # what the brain calls while it answers
            return "Later."
        confirm.begin_turn("nah I'm sorted")
        self.addCleanup(confirm.end_turn)
        events, _printed = self.run_loop(["what time is it", "nah I'm sorted", "oh, and the date", None], ["It is three.", goodbye, "The 26th."])
        self.assertEqual(events[-6:], ["record(timeout=8.0)", "reply(nah I'm sorted)", "record(timeout=5.0)",
                                                  "reply(oh, and the date)", "record(timeout=8.0)", "wake"])
        self.assertFalse(conversation.take_ended())

    def test_his_own_echo_is_not_answered(self):
        events, printed = self.run_loop(["what time is it", "is three forty five"], ["It is three forty five."])
        self.assertEqual([e for e in events if e.startswith("reply")], ["reply(what time is it)"])
        self.assertIn("his own echo", printed)

    def test_zero_seconds_is_the_old_behaviour(self):
        events, printed = self.run_loop(["one", "two"], ["a", "b"], followup_seconds=0)
        self.assertEqual(events, ["wake", "record(timeout=None)", "reply(one)",
                                  "wake", "record(timeout=None)", "reply(two)", "wake"])
        self.assertNotIn("follow-up", printed)

    def test_after_a_failed_reply_you_can_say_it_again_without_the_wake_word(self):
        events, _ = self.run_loop(["one", "one again", None], [None, "Yes."])
        self.assertEqual(events, ["wake", "record(timeout=None)", "reply(one)", "record(timeout=8.0)", "reply(one again)", "record(timeout=8.0)", "wake"])


class OneReplyAtATimeTests(unittest.TestCase):
    def test_nothing_from_the_old_reply_starts_after_interrupt(self):
        class Sd:  # records when each sentence's sound starts
            def __init__(self):
                self.starts, self.stopped = [], threading.Event()

            def play(self, audio, rate):
                self.starts.append(time.perf_counter())

            def wait(self):
                self.stopped.wait(0.002)

            def stop(self):
                pass

        voice = types.SimpleNamespace(synthesize=lambda s: [types.SimpleNamespace(
            audio_int16_array=np.full(100, 1000, dtype=np.int16), sample_rate=22050)])
        for _ in range(30):  # a race, so try it many times
            fake = Sd()
            with mock.patch.object(tts, "sd", fake):
                speaker = tts.Speaker(voice=voice)
                for i in range(40):
                    speaker.speak_part(f"Sentence {i}.")
                time.sleep(0.003)
                speaker.interrupt()
                cut = time.perf_counter()
                time.sleep(0.05)
                self.assertEqual([t for t in fake.starts if t > cut], [])

    def test_barge_flag_is_set_before_the_sound_is_stopped(self):
        seen = []

        class Speaker:
            def is_speaking(self):
                return True

            def playback_rms(self):
                return 0.0

            def interrupt(self):
                seen.append(barge.interrupted)  # the reply thread must already be able to see it

        class Vad:
            def reset(self):
                pass

            def process(self, frame):
                return 0.95

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                return np.full((n, 1), 0.1, dtype=np.float32), False

        barge = bargein.MicBarge(vad=Vad(), open_stream=Stream, mode="voice")
        barge.start(Speaker())
        end = time.time() + 3
        while not seen and time.time() < end:
            time.sleep(0.005)
        barge.stop()
        self.assertEqual(seen, [True])

    def test_talking_over_a_tool_call_does_not_play_the_old_answer(self):
        spoken = []
        speaker = types.SimpleNamespace(speak=spoken.append, speak_part=spoken.append, wait=lambda: None,
                                        played_text=lambda: "", first_speech_seconds=lambda: None)
        barge = types.SimpleNamespace(interrupted=False, stop_seconds=0.1, captured=[], start=lambda s: None, stop=lambda: None)

        def ask(text, on_sentence=None):
            barge.interrupted = True  # you spoke while the tool ran: no sentence was streamed yet
            return "The old full answer."
        brain = types.SimpleNamespace(ask=ask, mark_interrupted=lambda *a: None, active="gemini")
        log = pathlib.Path(tempfile.mkdtemp()) / "latency.log"  # not the shared one: other tests read it
        with contextlib.redirect_stdout(io.StringIO()), mock.patch.object(latency, "LOG_PATH", log):
            result = main.reply(brain, "q", speaker, barge=barge)
        self.assertEqual(spoken, [])
        self.assertIsNone(result)  # no follow-up window after an interrupted reply


if __name__ == "__main__":
    unittest.main()
