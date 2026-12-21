"""Soak tests: the whole listening side many times in a row, on ONE shared mic, with a stateful fake wake model.
The fake model keeps a buffer of the last frames like the real openWakeWord does, so anything not reset between
wakes (model buffer, gain, voice detector, mic stream) shows up as a miss on wake 2, 3, ... 20.

Each "sound" in the fake room is a constant frame value, so the fake voice detector and fake Whisper can tell them apart:
  noise 0.001 | beep: a 0.3 tone (the voice detector says 0.15, the model ignores it) | voices 0.030-0.034 (one value per utterance)
(Named to sort after test_commands, which swaps in a fake Gemini library before jarvis.brain loads.)"""
import contextlib
import io
import os
import pathlib
import sys
import tempfile
import threading
import time
import types
import unittest
from collections import deque
from unittest import mock

import numpy as np

os.environ.setdefault("JARVIS_DB", os.path.join(tempfile.mkdtemp(), "soak.db"))
os.environ.setdefault("GEMINI_API_KEY", "fake-key")
for name in ("sounddevice", "piper_tts"):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("play", None)
sys.modules["piper_tts"].__dict__.setdefault("PiperVoice", object)

from jarvis import config, latency, main, mic as mic_module, tts, wake  # noqa: E402
from jarvis.gain import AutoGain  # noqa: E402
from jarvis.voiceloop import State, VoiceLoop  # noqa: E402

from unittest import mock as _mock  # noqa: E402
from jarvis.tools import apps as _apps  # noqa: E402

# Opening an app no longer asks (PR 4), so these tests that exercise the yes/no flow switch the question back on for app opening
_ASK_FOR_APPS = _mock.patch.object(_apps, "_needs_question", lambda name: True)


NOISE, BEEP = 0.001, 0.3
WAKE_VOICE, REQUEST, FOLLOW = 0.030, 0.031, 0.032
TEXT = {WAKE_VOICE: "hey jarvis", REQUEST: "how tall is mount everest", FOLLOW: "and tomorrow"}


def frames(value, n):
    return [value] * n


class Room:
    """The fake microphone device. `queue_sound` schedules frames; otherwise it is quiet room noise."""

    def __init__(self):
        self.pending = deque()
        self.lock = threading.Lock()
        self.reads = 0

    def queue_sound(self, values):
        with self.lock:
            self.pending.extend(values)

    def open_stream(self):
        room = self

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                time.sleep(0.0004)  # a real device paces the frames; this keeps the test fast
                room.reads += 1
                with room.lock:
                    value = room.pending.popleft() if room.pending else NOISE
                if value == BEEP:  # a real tone, so nothing mistakes it for a voice
                    return (BEEP * np.sin(np.arange(n) * 0.35)).astype(np.float32).reshape(-1, 1), False
                return np.full((n, 1), value, dtype=np.float32), False
        return Stream()


class Vad:
    """A fake silero-vad: sure about the voices, unsure about the beep, silent on noise."""

    def reset(self):
        pass

    def process(self, frame):
        if float(np.std(frame)) > 0.05:
            return 0.15  # the beep: a tone, not a voice (real PC: peak 0.16 for ding + hum)
        v = float(np.max(np.abs(frame)))
        return 0.9 if 0.02 < v < 0.05 else 0.0


class StatefulModel:
    """Like openWakeWord: scores the LAST 8 blocks it was given (not just the newest one). Only reset() clears them.
    Louder = surer, like the real model. `deaf=True`: never fires (to test the Whisper way alone)."""

    def __init__(self, deaf=False):
        self.buffer, self.deaf, self.resets = deque(maxlen=8), deaf, 0

    def reset(self):
        self.buffer.clear()
        self.resets += 1

    def predict(self, block):
        voice_like = float(np.std(block.astype(np.float32))) < 100  # the fake voices are steady; the beep is a tone
        self.buffer.append(float(np.max(np.abs(block.astype(np.int32)))) if voice_like else 0.0)
        if self.deaf or len(self.buffer) < 8:
            return {"hey_jarvis": 0.0}
        return {"hey_jarvis": min(1.0, float(np.mean(self.buffer)) / 12000)}


class Whisper:
    device = "cpu"

    def __init__(self):
        self.calls = []

    def transcribe(self, audio):
        values = [round(float(v), 3) for v in np.unique(np.round(np.abs(audio), 3))]
        heard = [TEXT[v] for v in (WAKE_VOICE, REQUEST, FOLLOW) if round(v, 3) in values]
        self.calls.append(heard)
        return " ".join(heard)


def make_listener(room, model):
    listener = object.__new__(wake.WakeListener)
    listener.wake, listener.vad = model, Vad()
    listener.gain, listener.fixed_gain = AutoGain(), None
    listener.last_score, listener.log = 0.0, lambda m: None
    listener.mic = mic_module.SharedMic(open_stream=room.open_stream).start()
    return listener


class TwentyWakesInARow(unittest.TestCase):
    def setUp(self):
        self.room = Room()
        self.patch = mock.patch.object(config, "WAKE_DEBUG", False)
        self.patch.start()

    def tearDown(self):
        self.patch.stop()
        if getattr(self, "listener", None) is not None:
            self.listener.mic.close()

    def beep_then_say(self, value=WAKE_VOICE):
        # exactly what the selftest does: a loud beep at the mic, then you say "hey jarvis" (0.8 s), then quiet
        return lambda: self.room.queue_sound(frames(BEEP, 3) + frames(NOISE, 4) + frames(value, 25))

    def test_twenty_wakes_in_a_row_all_by_the_model(self):
        self.listener = make_listener(self.room, StatefulModel())
        results = []
        # a strict threshold: only a full, well-boosted "hey jarvis" passes, so any leftover state (old frames in the
        # model, a gain stuck low, a stale stream) would turn wake 3 (or any other) into a miss
        strict = mock.patch.object(config, "WAKE_THRESHOLD", 0.9)
        strict.start()
        self.addCleanup(strict.stop)
        for _ in range(20):
            woke = self.listener.wait_for_wake_word(timeout=3.0, on_listening=self.beep_then_say())
            results.append((woke, self.listener.woke_by, round(self.listener.last_score, 2)))
            # and nothing left over: a wait with only room noise must NOT wake on the previous "hey jarvis"
            self.assertFalse(self.listener.wait_for_wake_word(timeout=0.15), "woke on leftover audio")
        self.assertEqual([r[0] for r in results], [True] * 20, results)
        self.assertTrue(all(r[1] == "model" for r in results), results)
        self.assertEqual(self.listener.mic.opened, 1)  # one stream for all 20, never reopened

    def test_the_old_gain_learned_from_the_beep_and_missed(self):
        # Proof the beep was a real problem: with the gain learning from every block (the old code), the beep sets
        # the level, the quiet "hey jarvis" right after it is barely boosted, and the stateful model misses.
        self.listener = make_listener(self.room, StatefulModel())
        old_apply = AutoGain.apply
        with mock.patch.object(AutoGain, "apply", lambda g, block, learn=True: old_apply(g, block, True)):
            woke = self.listener.wait_for_wake_word(timeout=1.0, on_listening=self.beep_then_say())
        self.assertFalse(woke)

    def test_twenty_wakes_in_a_row_by_whisper_when_the_model_misses(self):
        self.listener = make_listener(self.room, StatefulModel(deaf=True))
        whisper = Whisper()
        self.listener.transcribe = whisper.transcribe
        for i in range(20):
            woke = self.listener.wait_for_wake_word(timeout=3.0, on_listening=self.beep_then_say())
            self.assertTrue(woke, f"wake {i + 1} missed")
            self.assertEqual(self.listener.woke_by, "words")
            self.assertEqual(list(self.listener.wake_prefix), [])  # only "hey jarvis": nothing to carry into the request
        self.assertEqual(len(whisper.calls), 20)  # one short phrase each time, no extra Whisper work
        self.assertEqual(self.listener.mic.opened, 1)

    def test_whisper_wake_with_the_request_in_one_breath_keeps_the_request(self):
        self.listener = make_listener(self.room, StatefulModel(deaf=True))
        self.listener.transcribe = Whisper().transcribe
        say = lambda: self.room.queue_sound(frames(WAKE_VOICE, 20) + frames(REQUEST, 30))
        self.assertTrue(self.listener.wait_for_wake_word(timeout=3.0, on_listening=say))
        prefix = np.concatenate(self.listener.wake_prefix)
        self.assertIn(REQUEST, np.round(prefix, 3))  # the request audio starts the recording

    def test_talk_without_jarvis_does_not_wake(self):
        self.listener = make_listener(self.room, StatefulModel(deaf=True))
        self.listener.transcribe = Whisper().transcribe
        say = lambda: self.room.queue_sound(frames(REQUEST, 30))
        self.assertFalse(self.listener.wait_for_wake_word(timeout=0.6, on_listening=say))


@_ASK_FOR_APPS
class TenFullCycles(unittest.TestCase):
    """wake -> request -> answer -> beep -> follow-up -> answer -> beep -> silence -> idle, ten times, on one mic."""

    class FakeSd:
        def play(self, audio, rate):
            pass

        def wait(self):
            pass

        def stop(self):
            pass

    class Voice:
        def synthesize(self, text):
            yield types.SimpleNamespace(audio_int16_array=np.zeros(200, dtype=np.int16), sample_rate=22050)

    class Brain:
        active = "gemini"

        def __init__(self):
            self.asked = []

        def ask(self, text, on_sentence=None, timings=None):
            self.asked.append(text)
            answer = f"Answer {len(self.asked)}."
            if on_sentence:
                on_sentence(answer)
            return answer

        def mark_interrupted(self, text, heard):
            pass

    def test_ten_cycles_wake_answer_followup_idle(self):
        cycles = 10
        room = Room()
        patches = [mock.patch.object(tts, "sd", self.FakeSd()),
                   mock.patch.object(latency, "LOG_PATH", pathlib.Path(tempfile.mkdtemp()) / "latency.log"),
                   mock.patch.object(config, "FOLLOWUP_SETTLE", 0), mock.patch.object(config, "FOLLOWUP_SECONDS", 2.0),
                   mock.patch.object(config, "WAKE_DEBUG", False)]
        for p in patches:
            p.start()
            self.addCleanup(p.stop)
        listener = make_listener(room, StatefulModel())
        self.addCleanup(listener.mic.close)
        whisper = Whisper()
        listener.transcribe = whisper.transcribe
        speaker = tts.Speaker(voice=self.Voice(), engine="fake")
        self.addCleanup(speaker.interrupt)

        # what "you" do each time a part of Jarvis starts listening: wake, request, follow-up, then stay quiet
        script = []
        for _ in range(cycles):
            script += [frames(WAKE_VOICE, 25), frames(REQUEST, 20), frames(FOLLOW, 20), []]
        beeps = []
        real_add = listener.mic._add

        def tune_in(q):
            real_add(q)
            if not script:
                raise KeyboardInterrupt  # all cycles done: stop the loop
            room.queue_sound(frames(NOISE, 5) + script.pop(0))
        listener.mic._add = tune_in

        brain = self.Brain()
        loop = VoiceLoop(brain, speaker, listener, whisper, main.reply, None, None,
                         sleep=lambda s: None, say=lambda m: None,
                         on_window_open=lambda: (beeps.append(1), room.queue_sound(frames(BEEP, 3))))
        with contextlib.redirect_stdout(io.StringIO()):
            loop.run()

        self.assertEqual(len(brain.asked), 2 * cycles, brain.asked)
        self.assertEqual(brain.asked, ["how tall is mount everest", "and tomorrow"] * cycles)
        wakes = [r for s, r in loop.trace if s is State.LISTENING]
        self.assertEqual(wakes, ["wake word"] * cycles)  # every wake on the first try, by the model
        accepted = sum(1 for a, b in zip(loop.trace, loop.trace[1:]) if a[0] is State.FOLLOWUP and b[0] is State.THINKING)
        self.assertEqual(accepted, cycles)  # every follow-up picked up without the wake word
        closed = [r for s, r in loop.trace if s is State.IDLE and r == "silence"]
        self.assertEqual(len(closed), cycles)  # and every window closed back to idle on silence
        self.assertEqual(len(beeps), 2 * cycles)  # a beep each time the window opened
        self.assertEqual(listener.mic.opened, 1)
        self.assertEqual(listener.wake.resets, cycles + 1)  # re-armed on every way into waiting


if __name__ == "__main__":
    unittest.main()
