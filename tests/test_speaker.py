"""2 January: "Only the browsers and the Claude app are running" was said while other windows were open."""
import unittest
from unittest import mock

import conversation as conv  # noqa: F401  (fake SDK and sound library first)
from jarvis import request, winfocus

OPEN = [(1, "YouTube - Google Chrome"), (2, "Claude"), (3, "Discord"), (4, "Jarvis")]


class OnlyWhatIsReallyOpen(unittest.TestCase):
    def test_a_window_still_open_stops_the_sentence(self):
        req = request.Request("Close everything except the browsers and the Claude app.")
        with mock.patch.object(winfocus, "windows", lambda: OPEN):
            self.assertTrue(req.false_claim("Only the browsers and the Claude app are running."))
        self.assertIn("Discord", req.problem())

    def test_a_true_one_is_said(self):
        req = request.Request("What is open?")
        with mock.patch.object(winfocus, "windows", lambda: OPEN[:2]):
            self.assertFalse(req.false_claim("Only the browsers and the Claude app are running."))


if __name__ == "__main__":
    unittest.main()
