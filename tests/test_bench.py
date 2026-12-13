import os
import tempfile
import types
import unittest

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "b.db")

from jarvis import bench  # noqa: E402


class Fakes:
    class Voice:
        def synthesize(self, text):
            return [types.SimpleNamespace(audio_int16_array=[0] * 10, sample_rate=22050)]

    class Speaker:
        voice = None

        def __init__(self):
            self.voice = Fakes.Voice()
            self.parts = []

        def speak_part(self, s):
            self.parts.append(s)

        def speak(self, s):
            self.parts.append(s)

        def wait(self):
            pass

        def first_speech_seconds(self):
            return 0.1

    class Stt:
        def transcribe(self, audio):
            return "what time is it"

    class Brain:
        def __init__(self, stream):
            self.stream, self.timings = stream, {}

        def ask(self, text, on_sentence=None):
            if self.stream:
                self.timings = {"first_token": 0.2, "first_sentence": 0.3}
                on_sentence("It is noon.")
            return "It is noon."


class BenchTests(unittest.TestCase):
    def run_one(self, stream):
        speaker = Fakes.Speaker()
        result = bench.run_backend("x", Fakes.Brain(stream), Fakes.Stt(), speaker, lambda chunks: [0.0], runs=1, prompts=["hi", "yo"])
        return result, speaker

    def test_streaming_backend_uses_first_sentence_time(self):
        result, speaker = self.run_one(True)
        self.assertEqual(len(result["rows"]), 2)  # the warm-up run is not counted
        row = result["rows"][0]
        self.assertAlmostEqual(row["total"], row["transcribe"] + 0.3 + 0.1)
        self.assertEqual(speaker.parts[0], "It is noon.")

    def test_non_streaming_backend_speaks_the_whole_answer(self):
        result, speaker = self.run_one(False)
        self.assertGreaterEqual(result["rows"][0]["llm_first_sentence"], 0)
        self.assertIn("It is noon.", speaker.parts)

    def test_table_marks_target(self):
        result, _ = self.run_one(True)
        out = bench.table([result], target=5.0)
        self.assertIn("| x |", out)
        self.assertIn("YES", out)
        self.assertIn("no (target 0.1s)", bench.table([result], target=0.1))


if __name__ == "__main__":
    unittest.main()
