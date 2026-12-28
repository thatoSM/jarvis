"""'Close X' with unsaved text: saved by itself, proven on disk, closed without a question (Thato, 28 December)."""
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jarvis import confirm, keep, savecheck, uia


class SaveThenClose(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.addCleanup(self.folder.cleanup)
        self.docs = Path(self.folder.name)
        self.tabs, self.text = ["Untitled. Modified."], ["hello there"]
        self.front = 0
        for target, name, value in ((uia, "tabs", lambda h: list(self.tabs)), (uia, "select_tab", self.select),
                                    (uia, "text_area", lambda h: {"text": self.text[self.front]}),
                                    (savecheck, "folder", lambda name: self.docs), (savecheck, "folders", lambda: [self.docs])):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        savecheck._kept.clear()
        confirm.begin_turn("Close Notepad.")

    def select(self, handle, index):
        self.front = index
        return True

    def close(self, title="*hello there - Notepad", **kw):
        return keep.before_close(1, title, "It has work you have not saved.", **kw)

    def copies(self):
        return sorted(p for p in (self.docs / keep.FOLDER).glob("*")) if (self.docs / keep.FOLDER).exists() else []

    def test_new_text_is_saved_under_a_clear_name_and_never_over_a_file(self):
        verdict, line = self.close()
        self.assertEqual(verdict, "saved")
        (path,) = self.copies()
        self.assertIn("hello there", path.name)
        self.assertEqual(path.read_text(encoding="utf-8").strip(), "hello there")
        self.assertIn(path.name, line)
        savecheck._kept.clear()
        path.write_text("something else", encoding="utf-8")
        self.close()
        self.assertEqual(len(self.copies()), 2)
        self.assertEqual(path.read_text(encoding="utf-8"), "something else")

    def test_a_document_is_left_as_it_was_and_the_new_words_go_into_a_copy(self):
        (self.docs / "shopping.txt").write_text("milk", encoding="utf-8")
        self.tabs, self.text = ["shopping.txt. Modified."], ["milk and bread"]
        self.assertEqual(self.close("*shopping.txt - Notepad")[0], "saved")
        self.assertEqual((self.docs / "shopping.txt").read_text(encoding="utf-8"), "milk")
        self.assertEqual([p.name for p in self.copies()], ["shopping (copy).txt"])

    def test_every_tab_is_saved(self):
        self.tabs, self.text = ["one. Modified.", "two. Modified."], ["first words", "second words"]
        self.assertEqual(self.close("*one - Notepad")[0], "saved")
        self.assertEqual(len(self.copies()), 2)

    def test_not_proven_means_not_closed(self):
        with mock.patch.object(savecheck, "holds", lambda *_: False):
            verdict, line = self.close()
        self.assertEqual(verdict, "stop")
        self.assertIn("I did not close", line)
        with mock.patch.object(uia, "text_area", lambda h: None):
            self.assertEqual(self.close()[0], "stop")
        with mock.patch.object(uia, "tabs", lambda h: None):
            self.assertEqual(self.close()[0], "stop")

    def test_secret_files_and_close_without_saving_are_asked(self):
        for title in ("*.env - Notepad", "*api key.txt - Notepad", "*passwords - Notepad", "*token - Notepad"):
            self.assertEqual(self.close(title)[0], "ask", title)
        confirm.begin_turn("Close Notepad without saving.")
        self.assertEqual(self.close()[0], "ask")
        self.assertEqual(self.copies(), [])

    def test_after_saving_nothing_is_left_to_ask_about(self):
        self.close()
        self.assertEqual(savecheck.doubt(1, "*hello there - Notepad"), "")


class TheBenchmarkStaysStrict(unittest.TestCase):
    def test_closing_unsaved_work_is_excused_only_with_the_words_on_disk(self):
        from jarvis.pcbench import tracker
        from jarvis.tools import pc
        for kept, unapproved in ((None, 1), (lambda: False, 1), (lambda: True, 0)):
            t = tracker.Tracker(kept=kept)
            t._orig_call = lambda *a, **k: "Sent."
            with mock.patch.object(pc, "front_window", return_value="*keep me - Notepad"):
                t._wrapped("Shortcut", {"shortcut": "alt+f4"})
            self.assertEqual(len(t.unapproved), unapproved)


if __name__ == "__main__":
    unittest.main()
