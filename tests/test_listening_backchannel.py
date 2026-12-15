"""Backchannels with a fake mic, fake voice detector and fake speaker. (Named to run after test_commands.)"""
import os
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "bc.db")
for name in ("sounddevice",):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)
sys.modules["sounddevice"].__dict__.setdefault("InputStream", None)

from jarvis import backchannel, confirm, wake  # noqa: E402

STEP = wake.VAD_BLOCK / wake.SAMPLE_RATE


class FakeSpeaker:
    def __init__(self):
        self.said = []

    def backchannel(self, phrase):
        self.said.append(phrase)
        return 0.3

    def prepare_backchannel(self, phrase):
        pass


class PolicyTests(unittest.TestCase):
    def make(self, **kw):
        return backchannel.Backchannel(FakeSpeaker(), min_speech=6, cooldown=12, phrases=["mm-hm", "uh-huh"], **kw)

    def test_needs_long_speech_and_a_pause(self):
        b = self.make()
        self.assertFalse(b.should_fire(10, 3.0, 0.5))  # spoke too little
        self.assertFalse(b.should_fire(10, 8.0, 0.1))  # no pause yet
        self.assertTrue(b.should_fire(10, 8.0, 0.5))

    def test_cooldown_and_rotating_phrases(self):
        b = self.make()
        b.fire(10)
        self.assertFalse(b.should_fire(15, 12.0, 0.5))  # only 5 s after the last one
        self.assertTrue(b.should_fire(23, 14.0, 0.5))
        b.fire(23)
        self.assertEqual(b.speaker.said, ["mm-hm", "uh-huh"])
        self.assertEqual(b.count, 2)
        b.new_request()
        self.assertEqual((b.count, b.should_fire(1, 8.0, 0.5)), (0, True))

    def test_never_during_a_yes_no_question(self):
        b = self.make()
        seen = []

        def asker(question):
            seen.append(b.should_fire(10, 20.0, 0.5))
            return True
        confirm.set_confirmer(asker)
        confirm.begin_turn()
        confirm.ask("Open Notepad?")
        confirm.end_turn()
        self.assertEqual(seen, [False])
        self.assertTrue(b.should_fire(10, 20.0, 0.5))  # and allowed again afterwards

    def test_off_without_phrases(self):
        self.assertFalse(backchannel.Backchannel(FakeSpeaker(), phrases=[]).should_fire(10, 20, 1))


class FakeVad:
    def reset(self):
        pass

    def process(self, block):
        return 0.9 if float(np.abs(block).mean()) > 0.05 else 0.0


class FakeMic:
    def __init__(self, frames):
        self.frames = list(frames)

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        return self.frames.pop(0).reshape(-1, 1), False


def frames(seconds, loud):
    return [np.full(512, 0.2 if loud else 0.0, dtype=np.float32)] * round(seconds / STEP)


class RecordRequestTests(unittest.TestCase):
    def listener(self):
        listener = wake.WakeListener.__new__(wake.WakeListener)
        listener.vad = FakeVad()
        return listener

    def record(self, mic_frames, bc=None, prefix=()):
        with mock.patch.object(wake.sd, "InputStream", lambda **kw: FakeMic(mic_frames), create=True):
            return self.listener().record_request(prefix, bc)

    def test_long_speech_with_a_pause_gets_one_mm_hm(self):
        speaker = FakeSpeaker()
        bc = backchannel.Backchannel(speaker, min_speech=2, cooldown=12, phrases=["mm-hm"])
        mic = frames(3, True) + frames(0.5, False) + frames(3, True) + frames(1.0, False) + frames(1, True)
        audio = self.record(mic, bc)
        self.assertEqual(speaker.said, ["mm-hm"])  # once: the second pause is inside the cooldown
        self.assertEqual(bc.count, 1)
        self.assertGreater(len(audio), 6 * 16000)

    def test_short_speech_gets_none(self):
        speaker = FakeSpeaker()
        bc = backchannel.Backchannel(speaker, min_speech=6, cooldown=12, phrases=["mm-hm"])
        self.record(frames(2, True) + frames(0.5, False) + frames(1, True) + frames(1.5, False) + frames(1, True), bc)
        self.assertEqual(speaker.said, [])

    def test_without_the_option_nothing_changes(self):
        audio = self.record(frames(2, True) + frames(1.5, False) + frames(1, True))
        self.assertGreater(len(audio), 2 * 16000)

    def test_prefix_audio_is_kept_and_counts_as_speech(self):
        prefix = frames(0.5, True)
        audio = self.record(frames(1, True) + frames(1.2, False) + frames(1, True), prefix=prefix)
        self.assertGreaterEqual(len(audio), (len(prefix) + len(frames(1, True))) * 512)

    def test_nothing_said_returns_empty(self):
        self.assertEqual(len(self.record(frames(6, False))), 0)


class FlagTests(unittest.TestCase):
    def test_backchannel_flag_needs_wake(self):
        os.environ["GEMINI_API_KEY"] = "k"
        from jarvis import main
        with mock.patch.object(main.sys, "argv", ["jarvis", "--backchannel"]):
            with self.assertRaises(SystemExit) as stop:
                main.main()
        self.assertIn("--wake", str(stop.exception))


if __name__ == "__main__":
    unittest.main()
