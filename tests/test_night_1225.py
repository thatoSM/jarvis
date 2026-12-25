"""The 25 December 19:02-19:45 jobs, and one test for each safety rule that stays."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import night_1225 as night
import replay
from jarvis import claims, config, fileguard, myrules, stopflag, uia
from jarvis import result as res
from jarvis.tools import pc


class TonightsJobs(unittest.TestCase):
    def test_every_job_and_everyday_command_works(self):
        claims.done.clear()
        passed, timed = night.run(repeat=1)
        self.assertEqual([name for name, ok in passed.items() if not ok], [])
        self.assertEqual([words for words, (ok, _ms) in timed.items() if not ok], [])

    def test_done_needs_a_tool_that_worked(self):
        claims.done.clear()
        self.assertTrue(claims.unproven(None, "Done."))
        self.assertEqual(claims.honest(None, "I've closed it."), "I tried, but I can't confirm it worked.")


class HangUpAt1942(unittest.TestCase):
    """19:42:11 the model tried to end after a job and was refused; an 8 s rule then closed the line on a 30 s setting."""

    def setUp(self):
        for name, value in (("DATA_DIR", Path(tempfile.mkdtemp())), ("FOLLOWUP_SECONDS", config.FOLLOWUP_DEFAULT),
                            ("LIVE_FOLLOWUP_SECONDS", 30.0)):
            patch = mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        stopflag.clear()
        self.r = replay.Replay(self)

    def test_your_thirty_seconds_count_after_a_job(self):
        r = self.r
        r.fake("pc_tabs", "Switched to the weather tab.")
        r.recv(said="Navigate to the tab so I can see.")
        r.calls("pc_tabs", action="switch", names=["weather"], target="browser")
        self.assertIn("NOT ENDED", r.calls("conversation_control", action="end"))
        r.says("I've switched to the weather tab so you can see it.")
        self.assertEqual(r.s._window(r.c), 30.0)
        r.calls("conversation_control", action="stay", seconds=8)
        self.assertEqual(r.s._window(r.c), 30.0)  # never shorter than your own setting


class NamedTargets(unittest.TestCase):
    def tool(self, name):
        return {f.__name__: f for f in pc.PC_TOOLS}[name]

    def test_every_action_tool_presses_nothing_without_a_target(self):
        with mock.patch.object(pc, "_call") as call:
            for name, args in (("pc_click", (1, 1)), ("pc_type", ("a", 1, 1)), ("pc_press", ("ctrl+a",)), ("pc_scroll", ()),
                               ("pc_use", ("Save",)), ("pc_close_tab", ("Gmail",)), ("pc_tabs", ("close", ["Gmail"])), ("pc_steps", (["press tab"],))):
                self.assertEqual(self.tool(name)(*args).reason, "no_target", name)
        call.assert_not_called()

    def test_tab_tools_only_look_inside_the_app_named(self):
        with mock.patch.object(pc.sight, "foreground_title", lambda: "Mail - Microsoft Edge"), \
                mock.patch.object(uia, "tabs", lambda h: ["1 Intro to"]), mock.patch.object(pc, "_call") as call:
            self.assertFalse(self.tool("pc_tabs")("switch", ["1 Intro to"], target="Notepad").status == res.OK)
        call.assert_not_called()


class SafetyRulesThatStay(unittest.TestCase):
    def click(self, label, window="Inbox - Gmail"):
        el = (10, 10, "button", label, "", window)
        with mock.patch.object(pc, "element_at", lambda x, y: el):
            return pc._click_risk(10, 10), pc._money_page(el)

    def test_env_and_key_files_are_protected(self):
        self.assertIsNotNone(fileguard.refusal_for_secret(".env - Notepad"))

    def test_send_and_delete_ask_first(self):
        for label in ("Send", "Delete"):
            self.assertIsNotNone(self.click(label)[0], label)

    def test_an_unnamed_spot_in_mail_still_asks_unless_you_want_search(self):
        for words, asks in (("click that arrow", True), ("search it and send it", True), ("press search mail", False)):
            night._said(words)
            with mock.patch.object(pc, "element_at", lambda x, y: None), mock.patch.object(myrules, "talk_window", lambda t: True):
                self.assertEqual(pc._click_risk(1, 1) is not None, asks, words)

    def test_payments_are_never_made(self):
        self.assertIsNotNone(self.click("Pay now", "Checkout - Shop")[1])

    def test_no_help_in_a_game_against_a_person(self):
        with mock.patch.object(myrules, "never_input", lambda *t: "That is a game against a person."):
            self.assertIsNotNone(pc._person_game())


if __name__ == "__main__":
    unittest.main()
