"""PR 6: self-recovery with ONE different try, and checking by picture when the element list does not change (Calculator)."""
import os
import sys
import time
import unittest

import numpy as np

os.environ.setdefault("GEMINI_API_KEY", "test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_commands  # noqa: F401,E402
from jarvis import mic as micmod  # noqa: E402
from jarvis.tools import pc  # noqa: E402


class GoodStream:
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self, n):
        time.sleep(0.001)
        return np.full((n, 1), 0.01, dtype=np.float32), False


class BadStream:
    def __enter__(self):
        raise OSError("device unavailable")

    def __exit__(self, *a):
        return False


class MicFallback(unittest.TestCase):
    def test_a_chosen_microphone_that_does_not_open_falls_back_once_to_the_default(self):
        m = micmod.SharedMic(open_stream=lambda: BadStream())
        m.fallback_stream = lambda: GoodStream()
        m.start()
        time.sleep(0.3)
        m.close()
        self.assertIsNone(m.error)
        self.assertGreater(m.frames, 5)

    def test_when_the_fallback_fails_too_it_stops_and_says_so_without_looping(self):
        m = micmod.SharedMic(open_stream=lambda: BadStream())
        m.fallback_stream = lambda: BadStream()
        m.start()
        time.sleep(0.3)
        m.close()
        self.assertIsNotNone(m.error)
        self.assertEqual(m.opened, 2)  # two different tries, then stop


class PictureCheck(unittest.TestCase):
    def test_a_changed_picture_verifies_a_click_whose_element_list_is_unchanged(self):
        before = frozenset({("button", "7", "Calculator")})
        pc._shot = before
        a = np.zeros((72, 128), dtype=np.int16)
        b = a.copy()
        b[5:8, 30:40] = 220  # the display shows a new digit
        pc._pic_prev, pc._pic_now = a, b
        verdict, _state = pc._verify("click", "screen text", before, "", None)
        self.assertTrue(verdict.startswith("Check: VERIFIED"), verdict)
        self.assertIn("picture", verdict)

    def test_nothing_changed_anywhere_is_still_not_verified(self):
        before = frozenset({("button", "7", "Calculator")})
        pc._shot = before
        a = np.zeros((72, 128), dtype=np.int16)
        pc._pic_prev, pc._pic_now = a, a.copy()
        from jarvis import config
        old, config.PC_VERIFY_WAIT = config.PC_VERIFY_WAIT, 0
        self.addCleanup(lambda: setattr(config, "PC_VERIFY_WAIT", old))
        verdict, _state = pc._verify("click", "screen text", before, "", None)
        self.assertIn("NOT VERIFIED", verdict)


if __name__ == "__main__":
    unittest.main()
