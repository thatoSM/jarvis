"""Checks the reply flow with a fake brain and fake speaker: no mic, speakers, GPU or network."""
import os
import tempfile
import unittest
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "main.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")

from jarvis import main


class FakeBrain:
    def ask(self, text):
        return f"You said {text}"


class FakeSpeaker:
    def __init__(self):
        self.spoken = []

    def speak(self, text):
        self.spoken.append(text)

    def wait(self):
        pass

    def first_speech_seconds(self):
        return 0.1


class MainFlowTests(unittest.TestCase):
    def test_reply_speaks_the_answer(self):
        speaker = FakeSpeaker()
        main.reply(FakeBrain(), "hello", speaker)
        self.assertEqual(speaker.spoken, ["You said hello"])

    def test_reply_survives_a_brain_error(self):
        brain = mock.Mock()
        brain.ask.side_effect = RuntimeError("quota")
        main.reply(brain, "hello", FakeSpeaker())  # must not raise

    def test_voice_confirmer_uses_transcript(self):
        speaker = FakeSpeaker()
        stt = mock.Mock()
        stt.transcribe.return_value = "yes please"
        ask = main.voice_confirmer(lambda: [0.1, 0.2], stt, speaker)
        self.assertTrue(ask("Open Notepad?"))
        stt.transcribe.return_value = ""
        self.assertFalse(ask("Open Notepad?"))  # heard nothing means no


if __name__ == "__main__":
    unittest.main()
