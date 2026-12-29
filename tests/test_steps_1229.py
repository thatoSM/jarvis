"""29 December 15:55: "Open Notepad and type my name, then close Notepad." The steps never closed it, and he said they had."""
import unittest
from types import SimpleNamespace
from unittest import mock

from jarvis import claims, confirm, fileguard, intent, result as res
from jarvis.tools import pc

WORDS = "Open Notepad and type my name, then close Notepad."
SAID = "Notepad is open with your name typed, and it has been closed."


def ran(steps, words=WORDS):
    parsed = [pc._parse_step(s) for s in steps]
    with mock.patch.object(intent, "heard", return_value=words):
        return pc._closing_left(res.ok("All steps done.", "checked"), parsed)


def req(*results):
    return SimpleNamespace(results=list(results), words=WORDS)


class ThenClose(unittest.TestCase):
    STEPS = ["open notepad", "wait_window Notepad", "window Notepad: Sam"]

    def test_the_close_left_out_is_asked_for(self):
        done = ran(self.STEPS)
        self.assertIn("NOT CLOSED YET", done)
        self.assertIn("target 'Notepad'", done)

    def test_closed_is_not_said_without_a_close(self):
        claims.done.clear()
        self.assertEqual(claims.unproven(req(("pc_steps", ran(self.STEPS))), SAID), "shut")

    def test_closed_is_said_after_a_close_that_worked(self):
        claims.done.clear()
        closed = res.ok("Closed it.", "the window is gone")
        self.assertEqual(claims.unproven(req(("pc_steps", ran(self.STEPS)), ("system_action", closed)), SAID), "")

    def test_a_close_step_counts(self):
        claims.done.clear()
        done = ran([*self.STEPS, "press alt+f4"])
        self.assertNotIn("NOT CLOSED", done)
        self.assertEqual(claims.unproven(req(("pc_steps", done)), SAID), "")

    def test_no_close_asked_nothing_added(self):
        self.assertNotIn("NOT CLOSED", ran(self.STEPS, "Open Notepad and type my name."))


class NewPage(unittest.TestCase):
    def wants(self, words, title="shopping.txt - Notepad"):
        confirm.begin_turn(words)
        with mock.patch.object(intent, "heard", return_value=words):
            return pc._wants_new_page(title)

    def test_open_and_type_goes_on_a_new_page(self):
        fileguard.forget()
        self.assertTrue(self.wants(WORDS, "*Milk and eggs - Notepad"))

    def test_a_named_file_or_an_addition_stays(self):
        for words in ("Open Notepad and type hello in shopping.txt", "Open Notepad and add milk to my list",
                      "Open Notepad and type hello at the end of that file", "Type hello"):
            self.assertFalse(self.wants(words), words)


if __name__ == "__main__":
    unittest.main()
