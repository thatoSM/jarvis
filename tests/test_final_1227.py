"""Found by the real-use test on GitHub: one close asked for twice closed four tabs, and "saved" was said over an open Save window."""
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import test_live_race as race
from jarvis import claims, myrules, request, result as res, sight
from jarvis.tools import pc


class SameCloseTwice(race.Race):
    def setUp(self):
        super().setUp()
        self.c.request = request.Request("close the last two tabs")

        async def run_one(fc, req):
            self.tools_run.append(fc.name)
            return res.ok("Closed 2 tabs.", "they are gone")
        self.s._run_one = run_one

    def test_the_same_close_runs_once_for_one_request(self):
        for _ in range(2):
            self.call("pc_tabs", action="close_last", names=["2"])
        self.assertEqual(self.tools_run, ["pc_tabs"])

    def test_a_switch_is_never_held_back(self):
        for _ in range(2):
            self.call("pc_tabs", action="switch", names=["last"])
        self.assertEqual(self.tools_run, ["pc_tabs", "pc_tabs"])


for name in [n for n in dir(race.Race) if n.startswith("test_")]:
    setattr(SameCloseTwice, name, None)  # those run in their own file
del race


class OnceOnly(unittest.TestCase):
    def test_closing_deleting_and_sending_have_a_key_and_looking_does_not(self):
        for name, args in (("delete_note", {"title": "a"}), ("pc_close_tab", {}), ("pc_press", {"keys": "Ctrl+W"}),
                           ("pc_tabs", {"action": "close_last"}), ("pc_steps", {"steps": ["click Send"]}),
                           ("system_action", {"action": "close_program"})):
            self.assertIsNotNone(request.once_key(name, args), name)
        for name, args in (("pc_press", {"keys": "tab"}), ("pc_tabs", {"action": "switch"}), ("get_time", {})):
            self.assertIsNone(request.once_key(name, args), name)

    def test_a_different_target_still_runs(self):
        req = request.Request("delete both notes")
        req.record("delete_note", {"title": "a"}, res.ok("Deleted.", "gone"))
        self.assertIsNotNone(req.gave_up("delete_note", {"title": "a"}))
        self.assertIsNone(req.gave_up("delete_note", {"title": "b"}))


class OnlyDocumentsAreAskedAbout(unittest.TestCase):
    def test_a_program_without_documents_closes_at_once(self):
        with mock.patch.object(myrules.uia, "tabs", lambda handle: ["one", "two"]):
            for title in ("Calculator", "Spotify Premium", "Settings"):
                self.assertEqual(myrules.unsaved_window(1, title), "", title)
            self.assertTrue(myrules.unsaved_window(1, "Untitled - Notepad"))


class SaveWindowLeftOpen(unittest.TestCase):
    def left(self, title, label="Save"):
        with mock.patch.object(sight, "foreground_title", lambda: title), mock.patch.object(pc, "PROOF_WAIT", 0.0):
            return pc._save_left_open(res.ok("Clicked.", "sent"), label)

    def test_not_saved_while_the_save_window_is_still_there(self):
        for title in ("Save As", "Confirm Save As"):
            done = self.left(title)
            self.assertNotEqual(done.status, res.OK)
            self.assertFalse(claims.is_save("pc_steps", {"steps": ["click Save"]}, done))

    def test_the_window_going_away_is_a_save(self):
        self.assertEqual(self.left("real use note.txt - Notepad").status, res.OK)

    def test_other_buttons_are_left_alone(self):
        self.assertEqual(self.left("Save As", "Cancel").status, res.OK)


if __name__ == "__main__":
    unittest.main()
