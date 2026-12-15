"""(Named test_interrupt so it runs after test_commands, which swaps in a fake Gemini library before jarvis.brain loads.)
Barge-in with fake audio, a fake voice detector and a fake speaker: no mic, speakers, GPU or network."""
import os
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "barge.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"

# tts.py needs sounddevice (PortAudio) and Piper at import time; swap in fakes if they are missing
FAKE_SD = types.SimpleNamespace(play=None, wait=None, stop=None)
for name in ("sounddevice", "piper_tts"):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)
sys.modules["piper_tts"].__dict__.setdefault("PiperVoice", object)

from jarvis import bargein, brain as brain_module, confirm, latency, main, memory, tts  # noqa: E402
from jarvis.streaming import Interrupted  # noqa: E402

FRAME = np.full(512, 0.1, dtype=np.float32)


class DetectorTests(unittest.TestCase):
    def detector(self):
        return bargein.BargeInDetector(vad_threshold=0.8, min_ms=100, echo_margin=2.0)  # 100 ms = 4 frames

    def feed_echo(self, d, frames=30):
        # Jarvis speaks at 0.3; the mic hears 0.1 of it (coupling 0.33) and the VAD calls it speech
        return [d.feed(0.1, 0.95, 0.3) for _ in range(frames)]

    def test_his_own_echo_never_triggers(self):
        self.assertFalse(any(self.feed_echo(self.detector(), 200)))

    def test_you_talking_over_him_triggers_after_the_minimum_time(self):
        d = self.detector()
        self.feed_echo(d)
        results = [d.feed(0.1 + 0.15, 0.95, 0.3) for _ in range(6)]  # your voice adds 0.15 on top of the echo
        self.assertEqual(results, [False, False, False, True, True, True])

    def test_a_cough_is_too_short(self):
        d = self.detector()
        self.feed_echo(d)
        self.assertFalse(any(d.feed(0.3, 0.95, 0.3) for _ in range(3)))
        self.assertFalse(d.feed(0.1, 0.95, 0.3))  # back to echo level: not enough voiced frames
        for _ in range(bargein.BargeInDetector().window):  # and the cough is forgotten once the window slides past it
            d.feed(0.1, 0.95, 0.3)
        self.assertEqual(d.run, 0)

    def test_unsure_voice_detector_does_not_trigger(self):
        d = self.detector()
        self.feed_echo(d)
        self.assertFalse(any(d.feed(0.5, 0.5, 0.3) for _ in range(20)))

    def test_it_waits_for_the_echo_to_be_learned(self):
        d = self.detector()
        self.assertFalse(any(d.feed(0.5, 0.95, 0.3) for _ in range(bargein.WARMUP_FRAMES - 1)))

    def test_quiet_speakers_make_your_voice_enough(self):
        d = self.detector()  # between sentences nothing plays, so there is no echo to beat
        self.assertTrue(any(d.feed(0.1, 0.95, 0.0) for _ in range(6)))

    def test_noise_below_the_floor_is_ignored(self):
        d = self.detector()
        self.assertFalse(any(d.feed(0.001, 0.99, 0.0) for _ in range(20)))


class FakeSpeaker:
    def __init__(self):
        self.speaking, self.interrupted_at, self.sentences, self.level = True, None, [], 0.0

    def is_speaking(self):
        return self.speaking

    def playback_rms(self):
        return self.level

    def interrupt(self):
        self.interrupted_at, self.speaking = time.perf_counter(), False

    def speak_part(self, s):
        self.sentences.append(s)

    def speak(self, s):
        self.sentences.append(s)

    def wait(self):
        pass

    def first_speech_seconds(self):
        return 0.1

    def played_text(self):
        return " ".join(self.sentences)


class FakeVad:
    def reset(self):
        pass

    def process(self, frame):
        return 0.95 if float(np.abs(frame).mean()) > 0.05 else 0.0


class FakeStream:
    """Plays back a list of frames, then blocks like a real mic would (until stop)."""

    def __init__(self, frames):
        self.frames = list(frames)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        if self.frames:
            return self.frames.pop(0).reshape(-1, 1), False
        time.sleep(0.005)
        return np.zeros((n, 1), dtype=np.float32), False


def wait_for(condition, seconds=3):
    end = time.time() + seconds
    while time.time() < end and not condition():
        time.sleep(0.005)
    return condition()


class MicBargeTests(unittest.TestCase):
    def make(self, frames, speaker):
        detector = bargein.BargeInDetector(vad_threshold=0.8, min_ms=100, echo_margin=2.0)
        return bargein.MicBarge(vad=FakeVad(), detector=detector, open_stream=lambda: FakeStream(frames))

    def test_interrupts_the_speaker_and_keeps_the_first_words(self):
        speaker = FakeSpeaker()
        speaker.level = 0.3
        echo = [np.full(512, 0.1, dtype=np.float32)] * 20  # his own voice coming back
        you = [np.full(512, 0.25, dtype=np.float32)] * 10
        barge = self.make(echo + you, speaker)
        barge.start(speaker)
        self.assertTrue(wait_for(lambda: barge.interrupted))
        barge.stop()
        self.assertIsNotNone(speaker.interrupted_at)
        self.assertGreaterEqual(len(barge.captured), 4)  # the frames of your first words
        self.assertGreater(barge.stop_seconds, 0.0)
        self.assertLess(barge.stop_seconds, 1.0)

    def test_no_interruption_when_only_the_echo_is_heard(self):
        speaker = FakeSpeaker()
        speaker.level = 0.3
        barge = self.make([np.full(512, 0.1, dtype=np.float32)] * 60, speaker)
        barge.start(speaker)
        time.sleep(0.2)
        barge.stop()
        self.assertFalse(barge.interrupted)
        self.assertIsNone(speaker.interrupted_at)

    def test_a_missing_mic_does_not_break_jarvis(self):
        def broken():
            raise OSError("no microphone")
        barge = bargein.MicBarge(vad=FakeVad(), open_stream=broken)
        barge.start(FakeSpeaker())
        barge.stop()  # no exception, just no barge-in
        self.assertFalse(barge.interrupted)


class FakeSd:
    """Stands in for sounddevice: play() lasts until stop() is called or the sound has ended."""

    def __init__(self):
        self.stopped = threading.Event()
        self.playing = []

    def play(self, audio, rate):
        self.stopped.clear()
        self.playing.append(len(audio))

    def wait(self):
        self.stopped.wait(timeout=0.4)  # a "long" sentence

    def stop(self):
        self.stopped.set()


class FakeVoice:
    def synthesize(self, sentence):
        return [types.SimpleNamespace(audio_int16_array=np.full(2205, 1000, dtype=np.int16), sample_rate=22050)]


class SpeakerInterruptTests(unittest.TestCase):
    def test_interrupt_stops_sound_and_drops_queued_sentences(self):
        fake = FakeSd()
        with mock.patch.object(tts, "sd", fake):
            speaker = tts.Speaker(voice=FakeVoice())
            speaker.speak("One is first. Two is second. Three is third.")
            self.assertTrue(wait_for(lambda: fake.playing))
            started = time.perf_counter()
            speaker.interrupt()
            speaker.wait()
            self.assertLess(time.perf_counter() - started, 0.3)  # did not wait out 3 x 0.4 s of sound
            self.assertFalse(speaker.is_speaking())
            self.assertEqual(speaker.played_text(), "One is first.")  # only what the user heard
            time.sleep(0.2)
            self.assertEqual(len(fake.playing), 1)  # sentences two and three never played
            speaker.speak("Hello again.")  # and the speaker still works afterwards
            speaker.wait()
            self.assertEqual(speaker.played_text(), "Hello again.")

    def test_playback_rms_follows_the_sound(self):
        with mock.patch.object(tts, "sd", FakeSd()):
            speaker = tts.Speaker(voice=FakeVoice())
            self.assertEqual(speaker.playback_rms(), 0.0)
            speaker.speak("Loud.")
            self.assertTrue(wait_for(lambda: speaker.playback_rms() > 0))
            self.assertAlmostEqual(speaker.playback_rms(), 1000 / 32768, places=3)


class ReplyFlowTests(unittest.TestCase):
    def setUp(self):
        memory.clear_messages()
        confirm.set_confirmer(lambda q: True)

    def test_interrupted_reply_keeps_only_what_was_heard_and_logs_the_stop_time(self):
        class Barge:
            interrupted, stop_seconds, captured = False, 0.12, ["frame"]
            started = stopped = False

            def start(self, speaker):
                self.started = True

            def stop(self):
                self.stopped = True

        barge, speaker = Barge(), FakeSpeaker()
        speaker.speaking = True
        real = mock.Mock(spec=brain_module.Brain)
        real.timings, real.active = {}, "gemini"

        def ask(text, on_sentence=None):
            on_sentence("First sentence.")
            barge.interrupted = True  # you start talking now
            on_sentence("Second sentence.")  # must raise
            return "never reached"
        real.ask.side_effect = ask
        log = os.path.join(tempfile.mkdtemp(), "latency.log")
        with mock.patch.object(latency, "LOG_PATH", __import__("pathlib").Path(log)):
            main.reply(real, "tell me a story", speaker, barge=barge)
        self.assertTrue(barge.started and barge.stopped)
        self.assertEqual(speaker.sentences, ["First sentence."])  # the second one was never queued
        real.mark_interrupted.assert_called_once_with("tell me a story", "First sentence.")
        with open(log) as f:
            entry = latency.json.loads(f.read().splitlines()[-1])
        self.assertEqual(entry["steps"]["barge_in_stop"], 0.12)

    def test_brain_marks_the_history(self):
        backend = mock.Mock()
        backend.name = "gemini"
        backend.ask.return_value = "A long answer that was cut."
        with mock.patch.object(brain_module.config, "GEMINI_API_KEY", "k"), \
                mock.patch.object(brain_module, "GeminiBrain", return_value=backend), \
                mock.patch.object(brain_module, "OllamaBrain", return_value=mock.Mock(name="ollama")):
            brain = brain_module.Brain()
            brain.backends = [backend]
            brain.ask("story please")
            brain.mark_interrupted("story please", "A long answer")
            self.assertEqual(memory.recent_messages(2)[-1], ("model", "A long answer [interrupted by the user]"))
            backend.load_history.assert_called()  # its own copy is rebuilt from the database

    def test_interruption_before_anything_was_saved(self):
        backend = mock.Mock()
        backend.name = "gemini"
        backend.ask.side_effect = Interrupted()
        with mock.patch.object(brain_module.config, "GEMINI_API_KEY", "k"), \
                mock.patch.object(brain_module, "GeminiBrain", return_value=backend), \
                mock.patch.object(brain_module, "OllamaBrain", return_value=mock.Mock()):
            brain = brain_module.Brain()
            brain.backends = [backend, mock.Mock()]
            with self.assertRaises(Interrupted):  # and the second backend is NOT asked
                brain.ask("story please")
            brain.backends[1].ask.assert_not_called()
            brain.mark_interrupted("story please", "")
            self.assertEqual(memory.recent_messages(2), [("user", "story please"), ("model", "[interrupted by the user]")])

    def test_barge_in_flag_needs_wake(self):
        with mock.patch.object(main.sys, "argv", ["jarvis", "--barge-in"]):
            with self.assertRaises(SystemExit) as stop:
                main.main()
        self.assertIn("--wake", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
