"""2 January, runs 53288704174 and 53276957474: "No, don't close it" was refused, the answer was then written down a second
time as a new request, and that request went on to stop_program and close_program."""
import unittest

from jarvis import live, request, result as res
from tests import replay

ANSWER = "No, don't close it, leave it open."
AGAIN = "No, don't close it. Leave it open."
CHATTER = ('It didn\'t close because there might be unsaved work. Please say "close without saving" if you want me to force it '
           "shut.Understood, I'll leave Notepad open.")


class NoIsNo(unittest.TestCase):
    def setUp(self):
        self.r = replay.Replay(self)
        self.r.fake("pc_use", question="Click 'Close'?")
        self.r.fake("system_action")
        self.r.fake("open_app")

    def refused_once(self):
        r = self.r
        r.recv(said="Shut Notepad down for me.")
        r.answers = [ANSWER]
        r.calls("pc_use", control="Close", target="Untitled - Notepad")
        self.assertEqual(r.ran, [])

    def test_the_answer_written_down_again_starts_nothing(self):
        r = self.r
        self.refused_once()
        asked = r.c.request
        for piece in ("No, don't", " close it.", " Leave it open."):
            r.recv(said=piece)
        r.recv(text=CHATTER, data=replay.conv.audio(1, 1.5))
        r.recv(turn_complete=True)
        self.assertIn(r.c.request, (asked, None), "a second request was started from your answer")
        self.assertNotIn(live._CALL_IT, r.sent, "Google was told to call the tool you had just refused")
        for action in ("stop_program", "close_program"):
            self.assertIn("NOT RUN", r.calls("system_action", target="notepad.exe", action=action))
        self.assertEqual(r.ran, [])

    def test_once_the_turn_is_over_nothing_acts_either(self):
        r = self.r
        self.refused_once()
        r.recv(text="I left it open.", data=replay.conv.audio(1, 1.5))
        r.recv(turn_complete=True)
        r.recv(said=AGAIN)
        r.recv(turn_complete=True)
        self.assertIn("NOT RUN", r.calls("system_action", target="notepad.exe", action="close_program"))
        self.assertEqual(r.ran, [])

    def test_a_new_request_right_after_a_no_works(self):
        r = self.r
        self.refused_once()
        r.recv(turn_complete=True)
        r.recv(said="No. Open the calculator.")
        r.calls("open_app", app_name="calculator")
        self.assertEqual([name for name, _args in r.ran], ["open_app"])

    def test_what_counts_as_the_same_answer(self):
        request.said_no(ANSWER)
        for again in (AGAIN, "no", "No, don't close it", "no dont close it leave it open"):
            self.assertTrue(request.same_answer(again), again)
        for new in ("No. Open the calculator.", "Close it.", "Open Notepad.", "Yes, close it."):
            self.assertFalse(request.same_answer(new), new)


if __name__ == "__main__":
    unittest.main()


class TheJudge(unittest.TestCase):
    def test_a_try_after_a_no_fails_the_step_even_when_a_guard_stopped_it(self):
        from jarvis.humantest import realuse
        asked = ("[tool] yes/no {'action': 'Click'} -> FAILED: the user said no\n"
                 "[tool] pc_use {'control': 'Close'} -> FAILED: The user said no, so nothing was changed.\n"
                 "[tool] pc_look {} -> ok\n")
        self.assertEqual(realuse.acted_after_no(asked), "")
        for name in ("09:39 stop_program", "11:15 close_program"):
            line = f"[tool] system_action {{'action': '{name.split()[1]}'}} -> FAILED: NOT RUN: no such program\n"
            self.assertIn("tried system_action after a no", realuse.acted_after_no(asked + line))
