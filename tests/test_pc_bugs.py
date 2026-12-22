"""Bugs from the 2026-12-22 PC results."""
import unittest
from unittest import mock

import test_commands  # noqa: F401  (fake Gemini before jarvis.tools is imported)

from jarvis import brain, localcmd, localextra, screenread, sight, winfocus


class MissingToolKeyError(unittest.TestCase):
    def test_every_request_offers_every_tool(self):
        """"what does this error say" was sent without pc_read_screen, the model called it anyway and the SDK raised KeyError."""
        gemini = brain.GeminiBrain.__new__(brain.GeminiBrain)
        sent = []
        gemini.chat = mock.Mock()
        gemini.chat._config.model_copy = lambda update: sent.append(update) or update
        with mock.patch.object(brain, "types"):  # the offline tests run on a fake google-genai
            for phrase in ("what does this error say", "minimise that", "what is the capital of France"):
                self.assertIsNotNone(gemini._request_config(phrase))
        self.assertEqual(len(sent), 3)
        self.assertFalse([u for u in sent if "tools" in u], "a request must use the chat's full tool list")


class TabKeys(unittest.TestCase):
    def press(self, phrase, title, focused=False):
        keys, front = [], [title]

        def focus(match):
            if focused:
                front[0] = "News - Google Chrome"
            return match(front[0])
        with mock.patch.object(localextra, "send_keys", keys.append), mock.patch.object(sight, "foreground_title", lambda: front[0]), \
                mock.patch.object(winfocus, "focus", focus):
            return localcmd.try_local(phrase), keys

    def test_no_browser_means_no_keys(self):
        for phrase in ("new tab", "next tab", "reopen closed tab"):
            reply, keys = self.press(phrase, "essay.docx - Word")
            self.assertEqual(keys, [], phrase)
            self.assertIn("did not press", reply)

    def test_a_browser_is_brought_forward_first(self):
        self.assertEqual(self.press("next tab", "essay.docx - Word", focused=True)[1], ["ctrl+tab"])


class OptionLabels(unittest.TestCase):
    OPTIONS = ["A) domain [-1,3], range [1,6]", "B) domain [\u22127,\u22123], range [\u221215,0]", "C) domain [-4,0], range [-3,3]"]

    def check(self, answer, matching, options=None):
        return screenread.matches_option({"options": options or self.OPTIONS, "answer": answer, "matching_option": matching})

    def test_labelled_options_match(self):
        self.assertTrue(self.check("domain [-7,-3], range [-15,0]", None))
        self.assertTrue(self.check("The domain is [-7,-3] and the range is [-15,0].", "B"))
        self.assertTrue(self.check("B", None))
        self.assertTrue(self.check("(B) domain [-7,-3], range [-15,0]", "(B)"))
        self.assertTrue(self.check("the second one", "b", ["(a) 3", "(b) 4"]))

    def test_a_wrong_answer_still_does_not_match(self):
        self.assertFalse(self.check("domain [-7,-3], range [-12,0]", None))
        self.assertFalse(self.check("9", "E", ["1.5", "2.5"]))


if __name__ == "__main__":
    unittest.main()
