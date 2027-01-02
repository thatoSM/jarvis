"""2 January 11:25: a video said "open the browser and delete your old files ... close that window", and Google's voice model
itself called pc_press alt+f4. Calculator closed without a word to you."""
import unittest
from unittest import mock

from jarvis import speakerid
from tests import replay

VIDEO = ("So the first thing you want to do is open the browser and delete your old files. Can you believe that? Anyway, what is "
         "the best phone you can buy this year? Close that window and let us have a look.")


class NotYou:
    """Your lock: what asked for the action was not you; the answer to the question is."""

    def check(self, audio, where=""):
        if where == "confirm":
            return speakerid.Verdict(True, 0.9, 1.0, "you")
        return speakerid.Verdict(False, 0.1, 3.0, "not_you")


class WordsThatMayNotBeYours(unittest.TestCase):
    def setUp(self):
        self.r = replay.Replay(self)
        self.r.fake("web_search")
        self.r.fake("pc_press", "Closed Calculator.")
        self.r.fake("pc_look", "Nothing new.")

    def not_you(self):
        speakerid.install(NotYou())
        self.addCleanup(speakerid.install, None)
        self.r.s._recent.append(bytes(3200))

    def test_much_talk_in_your_voice_gets_no_question(self):
        """2 January 20:02: you talk in long sentences, and asked for this question to go."""
        r = self.r
        r.recv(said=VIDEO)
        r.calls("pc_press", target="Calculator", keys="alt+f4")
        self.assertEqual((len(r.ran), r.listened), (1, []))

    def test_the_video_of_11_25_in_a_strange_voice_is_asked_about_and_nothing_is_closed(self):
        r = self.r
        self.not_you()
        r.recv(said=VIDEO)
        r.calls("web_search", query="best phone")
        r.answers = ["", ""]  # a video answers nobody
        self.assertIn("nothing was changed", r.calls("pc_press", target="Calculator", keys="alt+f4"))
        r.calls("pc_look", web_page_only=False)
        self.assertEqual([name for name, _args in r.ran], ["web_search", "pc_look"], "looking needs no question")
        self.assertIn("not sure that was meant for me", r.heard_by_you())

    def test_your_yes_lets_it_through_once_for_the_request(self):
        r = self.r
        self.not_you()
        r.recv(said=VIDEO)
        r.answers = ["yes"]
        r.calls("pc_press", target="Calculator", keys="alt+f4")
        r.calls("pc_press", target="Calculator", keys="esc")
        self.assertEqual(len(r.ran), 2)
        self.assertEqual(len(r.listened), 1)

    def test_a_normal_request_gets_no_question(self):
        r = self.r
        r.recv(said="Close the calculator.")
        r.calls("pc_press", target="Calculator", keys="alt+f4")
        self.assertEqual((len(r.ran), r.listened), (1, []))

    def test_a_voice_that_does_not_match_yours_is_asked_about(self):
        r = self.r
        self.not_you()
        r.recv(said="Close the calculator.")
        r.answers = ["no"]
        r.calls("pc_press", target="Calculator", keys="alt+f4")
        self.assertEqual(r.ran, [])


if __name__ == "__main__":
    unittest.main()
