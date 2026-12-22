"""PR 3 of the 2026-12-22 PC results: fewer model calls for screen questions, timed stages, mic judged after gain."""
import unittest
from unittest import mock

import numpy as np

import test_commands  # noqa: F401
from jarvis import brain, config, micpick, screenread


class ScreenPath(unittest.TestCase):
    PHRASES = ("what is on my screen", "read the question on my screen", "what does this error say")

    def test_plain_screen_questions_skip_the_model_rounds(self):
        asker = mock.Mock(active="gemini")

        def stream(text, on_sentence):
            screenread.mark("screenshot")
            return "read it"
        with mock.patch.object(screenread, "stream_answer", stream), mock.patch.object(config, "PC_CONTROL", True), \
                mock.patch.object(config, "SCREEN_STREAM", True), mock.patch.object(config, "GEMINI_API_KEY", "k"), \
                mock.patch.object(config, "DATA_DIR", mock.MagicMock()), mock.patch("builtins.open", mock.mock_open()):
            for phrase in self.PHRASES:
                self.assertEqual(screenread.answer(asker, phrase, lambda s: None), "read it", phrase)
                self.assertIn("screenshot +", screenread.last_timing)
                self.assertIn("total", screenread.last_timing)
        asker.ask.assert_not_called()

    def test_the_rounds_around_the_tool_think_little(self):
        gemini = brain.GeminiBrain.__new__(brain.GeminiBrain)
        gemini.chat = mock.Mock()
        with mock.patch.object(brain, "types"):
            gemini._request_config("solve the question on my screen")
        self.assertEqual(gemini.last_thinking, "minimal")


def speech(level):
    """1 s of quiet room, 2 s of "voice", 1 s of room."""
    rng = np.random.default_rng(1)
    room = lambda s: rng.normal(0, 0.0002, int(16000 * s))  # noqa: E731
    voice = level * np.sin(2 * np.pi * 220 * np.arange(32000) / 16000)
    return np.concatenate([room(1), voice, room(1)]).astype(np.float32)


class Mic(unittest.TestCase):
    def judge(self, level):
        a = speech(level)
        return micpick.verdict(micpick.measure(a), micpick.measure(micpick.after_gain(a)))

    def test_judged_after_gain(self):
        self.assertEqual(self.judge(0.008), "louder")
        self.assertEqual(self.judge(0.2), "fine")
        self.assertEqual(self.judge(0.0004), "quiet")

    def test_sound_mapper_is_skipped_only_when_there_is_a_real_mic(self):
        mapper, mic = (0, "Microsoft Sound Mapper - Input"), (1, "Microphone (USB)")
        self.assertEqual(micpick.real_devices([mapper, mic]), [mic])
        self.assertEqual(micpick.real_devices([mapper]), [mapper])


if __name__ == "__main__":
    unittest.main()
