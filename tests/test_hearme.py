"""-Mode hearme: each wrong word is put down to the microphone, the wake word, Whisper or Google."""
import unittest
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import hearme

RATE = hearme.RATE


def speech(level=0.2):
    rng = np.random.default_rng(1)
    quiet = rng.normal(0, 0.001, RATE).astype(np.float32)
    return np.concatenate([quiet, rng.normal(0, level, RATE).astype(np.float32), quiet])


def heard(text):
    return lambda audio: text


def woke(audio):
    return True, 0.9


class Hearing(unittest.TestCase):
    def judge(self, audio=None, wake=woke, whisper="Hey Jarvis, open notepad.", google="hey jarvis open notepad"):
        return hearme.judge(2, "open notepad", speech() if audio is None else audio, wake, heard(whisper), google)

    def test_all_heard(self):
        self.assertEqual(self.judge()["causes"], [])

    def test_each_cause_alone(self):
        self.assertEqual(self.judge(wake=lambda a: (False, 0.1))["causes"], [hearme.WAKE])
        row = self.judge(whisper="Hey Jarvis, open note pad please.")
        self.assertEqual(row["causes"], [], "the same letters split differently is not a mistake")
        row = self.judge(whisper="open nope hat")
        self.assertEqual((row["causes"], row["whisper_wrong"]), ([hearme.WHISPER], ["notepad -> nope hat"]))
        self.assertEqual(self.judge(google="open netflix")["causes"], [hearme.GOOGLE])
        self.assertEqual(self.judge(google=None)["causes"], [])

    def test_a_bad_recording_is_blamed_on_the_microphone_only(self):
        for audio in (np.zeros(0, np.float32), np.zeros(RATE * 2, np.float32), np.ones(RATE * 2, np.float32),
                      np.random.default_rng(2).normal(0, 0.1, RATE * 3).astype(np.float32)):
            row = self.judge(audio=audio, wake=lambda a: (False, 0.0), whisper="", google="")
            self.assertEqual(row["causes"], [hearme.MIC], row["mic"])

    def test_recordings_are_saved_checked_again_and_deleted(self):
        hearme.delete_all()
        hearme.save(1, speech())
        hearme.save(2, speech())
        text = hearme.run([1, 2], woke, heard("what time is it"), None, say=lambda line: None)
        self.assertIn("Google not tested", text)
        self.assertIn("| 2 | open notepad | Whisper |", text)
        self.assertNotIn("| 1 |", text)
        self.assertEqual(hearme.delete_all(), 1)
        self.assertFalse(hearme.folder().exists())

    def test_google_is_only_asked_after_a_yes(self):
        hearme.save(1, speech())
        self.addCleanup(hearme.delete_all)
        for answer, asked in (("no", False), ("yes", True)):
            with mock.patch.object(hearme, "real_google", lambda: heard("what time is it")) , mock.patch.object(hearme, "real_wake", lambda: woke), \
                    mock.patch.object(hearme.config, "GEMINI_API_KEY", "fake"), mock.patch("jarvis.stt.Transcriber", create=True) as stt:
                stt.return_value.transcribe = heard("what time is it")
                with mock.patch.object(hearme, "run", wraps=hearme.run) as ran:
                    hearme.main(["--again"], ask=lambda question: answer)
                self.assertEqual(ran.call_args.args[3] is not None, asked, answer)


if __name__ == "__main__":
    unittest.main()
