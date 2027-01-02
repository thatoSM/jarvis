"""2 January 16:01-16:02: the solver chose pc_use(Play, Riot Client) three times and old rules stopped it."""
import unittest
from unittest import mock

import conversation as conv  # noqa: F401  (fake SDK and sound library first)
from jarvis import request, solver
from jarvis import result as res

WINDOWS = ["Desktop", "Riot Client", "Some Popup"]
THIRD = ("That button is in the Riot Client app. You need to press it because it is the one that starts the game, the big one "
         "there on the left side.")


def job(words, acts=(), holders=("Riot Client",), windows=WINDOWS):
    req = request.Request(words)
    req.acts = list(acts)
    it = solver.Job(req, words, run=None, look=None, holders=lambda control: list(holders))
    it.titles, it.front, it.home = list(windows), windows[0], windows[0]
    return it


OPENED = [("open_app", {"app_name": "League of Legends"}, res.ok("Opened league of legends.", "a new window appeared"))]
PLAY = {"control": "Play", "window": "Riot Client"}


class TheLeaguePlayButton(unittest.TestCase):
    def setUp(self):
        solver.forget()
        self.addCleanup(solver.forget)

    def test_the_launcher_this_request_started_is_part_of_the_job(self):
        self.assertIsNone(job("Open League of Legends.", OPENED).gate("pc_use", PLAY))

    def test_a_control_you_name_that_only_one_window_has(self):
        self.assertIsNone(job("Press the play button in the right corner.").gate("pc_use", PLAY))

    def test_the_same_control_in_two_windows_is_asked_about(self):
        stop = job("Press the play button.", holders=("Riot Client", "Some Popup")).gate("pc_use", PLAY)
        self.assertIn("which", str(stop).lower())

    def test_the_job_just_before(self):
        job("Open League of Legends.", OPENED).remember()
        self.assertIsNone(job("Now press it.", holders=()).gate("pc_use", PLAY))

    def test_a_popup_you_did_not_name_is_left_alone(self):
        stop = job("Press the play button.").gate("pc_use", {"control": "Install now", "window": "Some Popup"})
        self.assertEqual(stop.reason, "own_window")

    def test_closing_and_typing_stay_as_strict(self):
        it = job("Press the play button.")
        self.assertEqual(it.gate("pc_press", {"keys": "alt+f4", "window": "Riot Client"}).reason, "own_window")
        self.assertEqual(it.gate("pc_use", {"control": "Play", "window": "Riot Client", "text": "hello"}).reason, "own_window")

    def test_an_explanation_does_not_stop_the_plan(self):
        plan = {"goals": [{"part": "press it", "proof": {"kind": "unchecked"}}], "skip": []}
        self.assertTrue(solver._covers(plan, THIRD))

    def test_an_action_you_asked_for_is_never_left_out(self):
        plan = {"goals": [{"part": "open Quill", "proof": {"kind": "open", "name": "Quill"}}], "skip": []}
        self.assertFalse(solver._covers(plan, "Open Quill and then close Zorp."))
        plan["goals"].append({"part": "close Zorp", "proof": {"kind": "gone", "name": "Zorp"}})
        self.assertTrue(solver._covers(plan, "Open Quill and then close Zorp."))

    def test_no_action_is_made_up(self):
        plan = {"goals": [{"part": "delete everything", "proof": {"kind": "unchecked"}}], "skip": []}
        self.assertFalse(solver._covers(plan, THIRD))


if __name__ == "__main__":
    unittest.main()
