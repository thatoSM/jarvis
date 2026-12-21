"""Master plan items 3 to 6: slow text requests, spoken screen answers, moved buttons and crashed apps, no fixed waits."""
import threading
import time
import unittest
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (fake Gemini before jarvis.tools is imported)
from jarvis import cancel, config, screenread, stopflag
from jarvis.tools import pc


class SlowRequests(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        stopflag.begin_task()

    def test_signals_then_gives_up_and_the_late_answer_is_cancelled(self):
        signals, late = [], []

        def slow():
            time.sleep(0.5)
            late.append(stopflag.cancelled())
            return "too late"

        with self.assertRaises(cancel.GaveUp):
            cancel.run(slow, slow=(0.05, lambda: signals.append(1)), give_up=0.2)
        time.sleep(0.45)
        self.assertEqual(signals, [1])
        self.assertEqual(late, [True])

    def test_your_yes_no_time_and_streamed_sentences_do_not_count(self):
        spoken = []

        def work():
            for i in range(6):
                time.sleep(0.05)
                spoken.append(i)
            return "ok"
        self.assertEqual(cancel.run(work, give_up=0.2, progress=lambda: len(spoken)), "ok")
        self.assertEqual(cancel.run(lambda: time.sleep(0.3) or "ok", give_up=0.2, paused=lambda: True), "ok")


class SpokenScreenAnswers(unittest.TestCase):
    def answer(self, chunks):
        said, order = [], []

        def ask(images, prompt):
            for c in chunks:
                order.append(("chunk", len(said)))
                yield c
        with mock.patch.object(screenread, "prepare", lambda raw: (b"j", (1, 1), False)):
            out = screenread.stream_answer("what does this say", said.append, grab=lambda: b"", ask=ask, title=lambda: "Notepad")
        return out, said, order

    def test_the_first_sentence_is_spoken_before_the_answer_is_complete(self):
        out, said, order = self.answer(["It is a shopping list. ", "It has milk ", "and bread."])
        self.assertEqual(said[0], "It is a shopping list.")
        self.assertEqual(order[-1][1], 1)  # one sentence was already out when the last piece arrived
        self.assertIn("bread", out)

    def test_a_bank_page_is_not_read(self):
        out = screenread.stream_answer("what does this say", lambda s: None, grab=lambda: self.fail("captured"), title=lambda: "FNB Online Banking")
        self.assertIn("did not look", out)

    def test_maths_is_not_streamed(self):
        brain = mock.Mock(active="gemini")
        with mock.patch.object(config, "PC_CONTROL", True), mock.patch.object(config, "GEMINI_API_KEY", "k"):
            self.assertTrue(screenread.can_stream("what does this say on my screen", brain))
            self.assertFalse(screenread.can_stream("solve this", brain))


class MovedAndCrashed(unittest.TestCase):
    def tearDown(self):
        pc.forget_screen()

    def screen(self, *elements):
        pc._elements = [(x, y, kind, name, "", window) for x, y, kind, name, window in elements]

    def test_a_moved_button_is_reported_not_clicked(self):
        self.screen((10, 10, "button", "ok", "App"))

        def moved():
            self.screen((90, 40, "button", "ok", "App"))
        with mock.patch.object(pc, "look_again", moved), mock.patch.object(pc, "_money_page", lambda *a: None):
            reply = pc._click_precheck(10, 10)
        self.assertIn("now at 90, 40", reply)

    def test_a_vanished_window_and_a_frozen_one_are_said(self):
        self.screen((1, 1, "button", "a", "Other"))
        self.assertIn("may have crashed", pc._app_trouble({"Paint", "Other"}))
        self.screen((1, 1, "button", "a", "Paint (Not Responding)"))
        self.assertIn("NOT repeated", pc._app_trouble({"Paint (Not Responding)"}))
        self.screen((1, 1, "button", "a", "Other"))
        self.assertEqual(pc._app_trouble({"Other"}), "")


class NoFixedWaits(unittest.TestCase):
    def test_it_returns_as_soon_as_the_screen_changed_and_settled(self):
        old, new = np.zeros((72, 128), dtype=np.int16), np.full((72, 128), 100, dtype=np.int16)
        clock = [0.0]
        frames = iter([old, new, new, new])
        changed = pc.wait_for_change(old, 0.8, grab=lambda: next(frames), sleep=lambda s: clock.__setitem__(0, clock[0] + s), clock=lambda: clock[0])
        self.assertTrue(changed)
        self.assertLess(clock[0], 0.2)

    def test_without_a_picture_it_waits_as_before(self):
        slept = []
        self.assertFalse(pc.wait_for_change(None, 0.25, sleep=slept.append))
        self.assertEqual(slept, [0.25])


if __name__ == "__main__":
    unittest.main()
