"""The 25 December 19:02-19:45 jobs, and one test for each safety rule that stays."""
import unittest
from unittest import mock

import night_1225 as night
from jarvis import claims, fileguard, myrules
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
