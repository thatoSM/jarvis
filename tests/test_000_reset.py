"""WHY the odd name: it sorts first, so `python -m unittest discover tests` loads the reset before any other test runs."""
import unittest

import reset_state  # noqa: F401
# WHY nothing from jarvis up here: this file loads first, and reading the config now would be before other tests set their keys


class Reset(unittest.TestCase):
    def test_1_leave_words_behind(self):
        from jarvis import confirm
        confirm.begin_turn("words an earlier test left")

    def test_2_they_are_gone(self):
        from jarvis import confirm
        self.assertEqual(confirm.current().words, "")
