"""25 December, 11:43:52-11:44:09: the question read the whole request back, and "Jarvis, ... yes" stopped him."""
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import confirm, live


class YesNo(unittest.TestCase):
    def test_his_name_with_an_answer_is_an_answer(self):
        heard = "voice (Whisper heard jarvis): 'Javis, CloseRideClank, Yes'"
        with mock.patch.object(confirm, "is_asking", lambda: True):
            self.assertTrue(live.LiveSession._is_answer(heard))
            self.assertTrue(live.LiveSession._is_answer("voice: hey jarvis"))
            self.assertFalse(live.LiveSession._is_answer("voice (Whisper heard jarvis): 'Jarvis, stop'"))
            self.assertFalse(live.LiveSession._is_answer("voice (Whisper heard stop): 'cancel'"))
            self.assertFalse(live.LiveSession._is_answer("Esc pressed twice"))
        self.assertFalse(live.LiveSession._is_answer(heard))  # no question open: the name still stops him
        self.assertTrue(confirm.is_yes("Jarvis, CloseRideClank, yes"))

    def test_the_question_does_not_read_your_request_back(self):
        asked = []
        confirm.set_confirmer(lambda q: asked.append(q) or True)
        self.addCleanup(confirm.set_confirmer, None)
        confirm.begin_turn("you said you'd close it when League launched and you didn't")
        confirm.permission("Close RiotClientServices and lose any unsaved work?")
        self.assertEqual(asked, ["Close RiotClientServices and lose any unsaved work?"])


if __name__ == "__main__":
    unittest.main()
