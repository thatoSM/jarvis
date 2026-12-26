"""The model calls pc_read_screen itself: the first sentence is spoken while Google is still writing, and it is said only once."""
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import brain, config, confirm, request, screenread


def grab():
    import io

    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (400, 300), "white").save(out, "PNG")
    return out.getvalue()


class SpeaksEarly(unittest.TestCase):
    def setUp(self):
        for target, name, value in ((config, "GEMINI_API_KEY", "k"), (config, "PC_CONTROL", True), (config, "SCREEN_STREAM", True),
                                    (screenread, "from_text", lambda q: None), (screenread, "_window_box", lambda size: None)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.events = []

    def stream(self, images, prompt):
        for piece in ("The total is 42. ", "It was paid ", "on Monday."):
            self.events.append("google writes " + piece.strip())
            yield piece

    def read(self, question, on_sentence):
        real = screenread.stream_answer
        with mock.patch.object(screenread, "stream_answer", lambda q, say, g, title=None: real(q, say, g, self.stream, title)):
            confirm.begin_turn(question)
            confirm.current().say = on_sentence
            return request.recorded(lambda question: screenread.read_screen(question, grab=grab, title=lambda: "Invoice"))(question)

    def test_the_first_sentence_is_spoken_before_the_last_words_arrive(self):
        result = self.read("how much is the invoice", lambda s: self.events.append("said " + s))
        self.assertLess(self.events.index("said The total is 42."), self.events.index("google writes on Monday."))
        self.assertIn("Do not repeat it", result)
        req = confirm.current()
        self.assertEqual(req.told_at, len(req.results))  # the model's next words are left out

    def test_the_models_retelling_is_not_said_again(self):
        heard = []

        class Backend:
            name = "gemini"

            def ask(_self, text, on_sentence=None, timings=None):
                req = confirm.current()
                on_sentence("The total is 42.")  # what the tool spoke
                req.results.append(("pc_read_screen", screenread.res.ok("read", "read")))
                req.told_at = len(req.results)
                on_sentence("Your invoice comes to 42.")
                return "Your invoice comes to 42."

            def load_history(_self):
                pass

        b = brain.Brain.__new__(brain.Brain)
        b.backends, b.active, b._down, b.timings, b.clock, b.notice = [Backend()], "gemini", {}, {}, lambda: 0.0, print
        with mock.patch.object(brain.memory, "save_message"):
            answer = b.ask("how much is the invoice", on_sentence=heard.append)
        self.assertEqual(heard, ["The total is 42."])
        self.assertEqual(answer, "The total is 42.")

    def test_maths_is_checked_first(self):
        self.assertFalse(screenread.may_stream("solve this equation"))


if __name__ == "__main__":
    unittest.main()
