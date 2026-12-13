import os
import tempfile
import types
import unittest

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "s.db")
os.environ["GEMINI_API_KEY"] = "fake-key"

from jarvis import brain as brain_module  # noqa: E402
from jarvis.streaming import SentenceStreamer  # noqa: E402


def chunk(text=None):  # shaped like a google-genai response chunk
    parts = [types.SimpleNamespace(text=text)] if text is not None else [types.SimpleNamespace(text=None, function_call=1)]
    return types.SimpleNamespace(candidates=[types.SimpleNamespace(content=types.SimpleNamespace(parts=parts))])


class StreamerTests(unittest.TestCase):
    def test_sentences_come_out_as_they_finish(self):
        got, timings = [], {}
        streamer = SentenceStreamer(got.append, timings)
        for piece in ["Hel", "lo there. How ", "are you? Fi", "ne"]:
            streamer.feed(piece)
        self.assertEqual(got, ["Hello there.", "How are you?"])  # "Fine" is not finished yet
        streamer.flush()
        self.assertEqual(got[-1], "Fine")
        self.assertEqual(streamer.text, "Hello there. How are you? Fine")
        self.assertLessEqual(timings["first_token"], timings["first_sentence"])

    def test_gemini_streams_and_skips_tool_call_chunks(self):
        class Chat:
            def send_message_stream(self, text):
                return iter([chunk(), chunk("Done, "), chunk("sir. Anything "), chunk("else?")])
        brain = brain_module.GeminiBrain.__new__(brain_module.GeminiBrain)
        brain.chat = Chat()
        got, timings = [], {}
        answer = brain.ask("hi", on_sentence=got.append, timings=timings)
        self.assertEqual(answer, "Done, sir. Anything else?")
        self.assertEqual(got, ["Done, sir.", "Anything else?"])
        self.assertIn("first_sentence", timings)

    def test_gemini_without_voice_does_not_stream(self):
        class Chat:
            def send_message(self, text):
                return types.SimpleNamespace(text="plain")
        brain = brain_module.GeminiBrain.__new__(brain_module.GeminiBrain)
        brain.chat = Chat()
        self.assertEqual(brain.ask("hi"), "plain")


if __name__ == "__main__":
    unittest.main()
