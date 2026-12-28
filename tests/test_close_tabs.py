"""Closing a window takes every tab with it, so every tab is checked, not only the one in front (27 December: ctrl+n had
left an empty Untitled tab in front, and "Close Notepad." closed the text behind it without asking)."""
import unittest
from unittest import mock

from jarvis import myrules


def why(names, title="Untitled - Notepad"):
    with mock.patch("jarvis.uia.tabs", return_value=names):
        return myrules.unsaved_window(7, title)


class EveryTab(unittest.TestCase):
    def test_unsaved_text_behind_an_empty_tab_is_asked_about(self):
        self.assertTrue(why(["do not lose this. Modified.", "Untitled. Unmodified."]))
        self.assertTrue(why(["*draft.txt", "Untitled"]))

    def test_all_tabs_saved_closes_without_asking(self):
        self.assertEqual(why(["notes.txt. Unmodified.", "Untitled. Unmodified."]), "")
        self.assertEqual(why(["notes.txt. Unmodified."], "notes.txt - Notepad"), "")
        self.assertEqual(why([], "notes.txt - Notepad"), "")  # a program without tabs: its title says it

    def test_when_it_cannot_tell_it_asks(self):
        self.assertTrue(why(["notes.txt", "Untitled"]))
        self.assertTrue(why(None))
        self.assertTrue(why(["Report", "Notes"], "Report - Word"))

    def test_a_program_without_documents_is_not_asked_about(self):
        self.assertEqual(why(None, "Calculator"), "")
        self.assertEqual(why(["Inbox", "GitHub"], "Inbox - Google Chrome"), "")

    def test_the_front_title_still_counts(self):
        self.assertTrue(why([], "*draft.txt - Notepad"))


if __name__ == "__main__":
    unittest.main()
