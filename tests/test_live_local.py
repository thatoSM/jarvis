"""PR 6 addition: simple commands and hard questions are handled locally in Live, once, and Gemini's own answer is dropped."""
import os
import sys
import time
import unittest
from types import SimpleNamespace as NS

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_commands  # noqa: E402,F401  (fake SDK first)
from jarvis import config, live, thinking  # noqa: E402


class Player:
    def __init__(self): self.cleared = 0
    def clear(self): self.cleared += 1


def session(handler=None, hard=None):
    s = live.LiveSession()
    s.local_handler, s.hard_handler = handler, hard
    s.spoken = []
    s.local_speak = s.spoken.append
    return s


def convo_with(text, at=0.0):
    c = live._Convo(time.monotonic)
    c.user_text, c.last_user_text_at, c.local_due = text, at, at
    return c


class LocalInLive(unittest.TestCase):
    def test_command_runs_once_and_drops_gemini(self):
        calls = []
        s = session(lambda t: calls.append(t) or "It is noon.")
        c, p, said = convo_with("what time is it"), Player(), []
        s._local_due(c, p, time.monotonic() + 1, said.append)
        s._local_due(c, p, time.monotonic() + 2, said.append)  # a second tick must not run it again
        self.assertEqual(calls, ["what time is it"])
        self.assertEqual(s.spoken, ["It is noon."])
        self.assertTrue(c.local_handled and c.drop_audio)
        self.assertEqual(len(s.local_log), 1)

    def test_not_a_command_is_left_to_gemini(self):
        s = session(lambda t: None)
        c = convo_with("tell me a joke")
        s._local_due(c, Player(), time.monotonic() + 1, print)
        self.assertFalse(c.local_handled)
        self.assertEqual(s.spoken, [])

    def test_hard_question_goes_to_text_model_and_is_spoken(self):
        s = session(lambda t: None, lambda t: "The range is minus fifteen to zero.")
        c = convo_with("solve two x plus three equals nine step by step")
        s._local_due(c, Player(), time.monotonic() + 1, print)
        for _ in range(50):
            if s.spoken:
                break
            time.sleep(0.05)
        self.assertEqual(s.spoken, ["The range is minus fifteen to zero."])

    def test_screen_questions_are_not_hard_questions(self):
        self.assertFalse(thinking.is_reasoning("solve the question on my screen"))
        self.assertTrue(thinking.is_reasoning("solve two x plus three equals nine"))


if __name__ == "__main__":
    unittest.main()
