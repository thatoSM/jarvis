"""27 Dec 07:50: pc_read_screen took 25 s, one step 16.5 s. No step of a look may now wait without a limit."""
import threading
import time
import unittest
from unittest import mock

try:
    import test_commands  # noqa: F401
except ImportError:
    from tests import test_commands  # noqa: F401

from jarvis import screenread  # noqa: E402


class NoStepWaitsForever(unittest.TestCase):
    def setUp(self):
        self.hung = threading.Event()
        self.addCleanup(self.hung.set)

    def test_a_slow_model_is_overtaken_by_the_second_one(self):
        def call(model):
            if model == "slow":
                self.hung.wait(30)
            return model

        began = time.monotonic()
        self.assertEqual(screenread.first_answer(call, ["slow", "quick"], 0.05), "quick")
        self.assertLess(time.monotonic() - began, 2.0)

    def test_a_quick_first_model_is_the_only_one_asked(self):
        asked = []
        self.assertEqual(screenread.first_answer(lambda m: asked.append(m) or m, ["a", "b"], 5.0), "a")
        self.assertEqual(asked, ["a"])

    def test_both_failing_gives_the_error(self):
        def call(model):
            raise ValueError(model)

        with self.assertRaises(ValueError):
            screenread.first_answer(call, ["a", "b"], 5.0)

    def test_both_hanging_stops_at_the_limit(self):
        with self.assertRaises(TimeoutError):
            screenread.first_answer(lambda m: self.hung.wait(30), ["a", "b"], 0.05, limit=0.2)

    def test_the_text_shortcut_gives_up_and_uses_the_picture(self):
        with mock.patch.object(screenread, "TEXT_WAIT", 0.05):
            began = time.monotonic()
            self.assertIsNone(screenread.from_text("when is the bus", "a long page of words " * 20, ask=lambda p: self.hung.wait(30)))
        self.assertLess(time.monotonic() - began, 2.0)

    def test_the_slow_helper_is_not_asked_for_the_picture(self):
        with mock.patch.object(screenread, "_grab_local", lambda: b"mine"), \
                mock.patch.object(screenread, "_grab_helper", lambda: self.fail("the helper was asked")):
            self.assertEqual(screenread._grab(), b"mine")

    def test_no_second_look_after_a_slow_first_one(self):
        asked = []

        def ask(images, prompt):
            asked.append(1)
            time.sleep(0.1)
            return '{"answer": "maybe", "confident": false, "options": []}'

        with mock.patch.object(screenread, "REREAD_WITHIN", 0.05):
            data = screenread.solve("what does it say", b"x", ask)
        self.assertEqual((len(asked), data["status"]), (1, "unsure"))


if __name__ == "__main__":
    unittest.main()
