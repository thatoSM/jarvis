"""Your corrections, the quiet-microphone warning and the quick checks."""
import tempfile
import time
import unittest
import unittest.mock
from pathlib import Path

from jarvis import config, fastpc, hearing, screenread  
from jarvis.tools import search  

class Corrections(unittest.TestCase):
    def setUp(self):
        patch = unittest.mock.patch.object(config, "DATA_DIR", Path(tempfile.mkdtemp()))
        patch.start()
        self.addCleanup(patch.stop)

    def test_a_correction_is_used_next_time(self):
        hearing.note("open note bad")
        hearing.note("No, I said open Notepad")
        self.assertEqual(hearing.fix("Open note bad."), "open Notepad")
        self.assertEqual(hearing.fix("open calculator"), "open calculator")

    def test_a_delete_is_never_learned(self):
        hearing.note("show my notes")
        hearing.note("no, I said delete my notes")
        self.assertEqual(hearing.fix("show my notes"), "show my notes")


class MicWarning(unittest.TestCase):
    def log(self, gain):
        path = Path(tempfile.mkdtemp()) / "wake.csv"
        path.write_text("time,how,score,threshold,frames,gain,heard\n" + f"t,words,0.4,0.5,0,{gain},x\n" * 5, encoding="utf-8")
        return hearing.mic_warning(path)

    def test_over_eight_times_is_warned(self):
        self.assertIn("13 times", self.log(13.1))
        self.assertEqual(self.log(1.2), "")


class QuickChecks(unittest.TestCase):
    def test_the_point_check_accepts_only_the_same_name(self):
        with unittest.mock.patch.object(fastpc, "names_at", lambda x, y: ["", "Send", "Chat"]):
            self.assertTrue(fastpc.still_there("send", 1, 1))
            self.assertFalse(fastpc.still_there("Delete", 1, 1))
            self.assertFalse(fastpc.still_there("", 1, 1))
        with unittest.mock.patch.object(fastpc, "names_at", lambda x, y: None):
            self.assertFalse(fastpc.still_there("Send", 1, 1))  # cannot tell: the whole screen is read

    def test_waiting_ends_the_moment_the_window_exists(self):
        seen = iter([[], [], [(1, "Untitled - Notepad")]])
        naps = []
        title = fastpc.wait_for_window("notepad", 5, windows=lambda: next(seen), focus=lambda m: True, sleep=naps.append)
        self.assertEqual((title, naps), ("Untitled - Notepad", [0.05, 0.05]))
        self.assertIsNone(fastpc.wait_for_window("x", 0, windows=lambda: [], focus=lambda m: True))

    def test_search_takes_the_first_good_answer_and_gives_up(self):
        slow = lambda q: time.sleep(2) or [("slow", "", "")]
        quick = lambda q: [("quick", "", "")]
        began = time.monotonic()
        self.assertEqual(search._first_good("x", (slow, quick), give_up=4)[0], [("quick", "", "")])
        self.assertLess(time.monotonic() - began, 1.8)
        self.assertEqual(search._first_good("x", (slow,), give_up=0.2)[0], [])

    def test_a_question_about_words_needs_no_picture(self):
        words = "Bus times. " * 40
        self.assertEqual(screenread.from_text("when is the next bus", words, ask=lambda p: "At nine."), "At nine.")
        self.assertIsNone(screenread.from_text("when is the next bus", words, ask=lambda p: "NOT_ENOUGH"))
        self.assertIsNone(screenread.from_text("what is in the picture", words, ask=lambda p: "x"))
        self.assertIsNone(screenread.from_text("when is the next bus", "File Edit", ask=lambda p: "x"))


if __name__ == "__main__":
    unittest.main()
