"""25 Dec 11:42:53: "I'll keep an eye out and close the Riot Client once League of Legends launches." with no tool call at all.
A promise to act later may only be said when something was started that will do it."""
import types
import unittest

from jarvis import checkpoint, claims

LINE = claims.LINES["later"]


def ran(*names):
    return types.SimpleNamespace(results=[(n, types.SimpleNamespace(status="ok")) for n in names], words="")


FALSE = [
    "Got it, I'll keep an eye out and close the Riot Client once League of Legends launches.",
    "Sure, I will watch for the download and tell you.",
    "Once League opens, I'll close the client.",
    "I'll close Steam as soon as the game starts.",
    "I'll wait for the video to finish and then close the tab.",
    "I'm watching for the window now.",
    "I'll remind you when the match begins.",
    "I'll let you know when the render is done.",
    "I'll definitely be able to keep tabs on your live stats during future matches.",
    "When the installer appears I'll click Next.",
]
FINE = [
    "I'll be right here whenever you need me.",
    "I'll wait for your answer.",
    "When you're ready, I'll start.",
    "Once you say yes, I'll close it.",
    "I'll be here ready to chat whenever you need me.",
    "I can't watch for that yet.",
    "I'll keep a sharp eye on the board and guide you to victory.",
    "Shall I remind you when it starts?",
    "Closed the Riot Client.",
    "I am still here. Let me know your next move when you're ready.",
    "I'll use the other window.",
]


class Promises(unittest.TestCase):
    def test_the_session_of_25_december(self):
        words = "Close the Riot Client app when League of Legends appears down there as its own app."
        self.assertTrue(claims.asks_write(words))  # so Live holds the whole answer and checks it before you hear it
        self.assertEqual(checkpoint.answer(None, FALSE[0]), LINE)

    def test_a_promise_with_nothing_behind_it_is_not_said(self):
        for said in FALSE:
            with self.subTest(said):
                self.assertEqual(claims.unproven(None, said), "later")
                self.assertEqual(claims.unproven(ran("pc_look", "open_app"), said), "later")

    def test_ordinary_answers_are_left_alone(self):
        for said in FINE:
            with self.subTest(said):
                self.assertNotEqual(claims.unproven(None, said), "later")

    def test_a_running_timer_backs_a_reminder_but_not_a_click(self):
        for said in ("I'll remind you when the 10 minutes are up.", "I'll let you know when the timer ends."):
            self.assertEqual(claims.unproven(ran("set_timer"), said), "")
        self.assertEqual(claims.unproven(ran("set_timer"), "I'll close the game when it ends."), "later")

    def test_the_truth_line_passes_its_own_check(self):
        self.assertEqual(claims.unproven(None, LINE), "")


if __name__ == "__main__":
    unittest.main()
