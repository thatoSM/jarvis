"""PR 1: Jarvis never types into, clears or replaces a document the user has open, and never touches .env / key / password files."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("GEMINI_API_KEY", "test")

import test_pc_control as base  # noqa: E402
from jarvis import fileguard, sight  # noqa: E402
from jarvis.tools import pc  # noqa: E402


def notepad(title):
    return f'window "{title}"\n├── (400,300) edit "Text editor"  [action: type]\n'


class FileProtection(base.PcBase):
    def setUp(self):
        super().setUp()
        fileguard.forget()
        self.addCleanup(fileguard.forget)
        patcher = mock.patch.object(sight, "foreground_title", lambda: self.front)
        patcher.start()
        self.addCleanup(patcher.stop)
        self.front = ""

    def open(self, title):
        self.front = title
        with open(self.screen_file, "w", encoding="utf-8") as f:
            f.write(notepad(title))
        pc.pc_look()

    def typed(self):
        return [c for c in self.calls() if c["tool"] in ("Type", "Shortcut")]

    def test_new_empty_tab_is_typed_into_without_asking(self):
        self.open("Untitled - Notepad")
        pc.pc_type("hello", 400, 300)
        self.assertEqual(self.confirm.asked, [])
        self.assertEqual(len(self.typed()), 1)

    def test_existing_document_asks_naming_the_file_and_no_means_nothing_typed(self):
        self.confirm.answer = False
        self.open("notes.txt - Notepad")
        pc.pc_type("hello", 400, 300)
        self.assertIn("notes.txt", self.confirm.asked[0])
        self.assertEqual(self.typed(), [])

    def test_unsaved_text_we_did_not_write_asks_but_our_own_does_not(self):
        self.open("*Untitled - Notepad")
        pc.pc_type("x", 400, 300)
        self.assertEqual(len(self.confirm.asked), 1)
        fileguard.forget()
        self.confirm.asked.clear()
        self.open("Untitled - Notepad")
        pc.pc_type("first", 400, 300)       # new empty tab: we now own it
        self.open("*Untitled - Notepad")
        pc.pc_type("second", 400, 300)
        self.assertEqual(self.confirm.asked, [])

    def test_clear_and_text_changing_keys_ask_in_an_existing_document(self):
        self.open("report.txt - Notepad")
        pc.pc_type("x", 400, 300, clear=True)
        self.assertEqual(len(self.confirm.asked), 1)
        for keys in ("ctrl+a", "backspace", "ctrl+x", "ctrl+v", "delete"):
            self.confirm.asked.clear()
            pc.pc_press(keys)
            self.assertEqual(len(self.confirm.asked), 1, keys)
            self.assertIn("report.txt", self.confirm.asked[0])

    def test_keys_are_free_in_a_new_empty_tab_and_in_a_browser(self):
        self.open("Untitled - Notepad")
        pc.pc_press("ctrl+a")
        self.front = "Google - Chrome"
        pc.pc_press("backspace")
        self.assertEqual(self.confirm.asked, [])

    def test_batches_stop_at_an_existing_document(self):
        self.confirm.answer = True
        self.open("notes.txt - Notepad")
        out = pc.pc_steps(["type 400,300 hi"])
        self.assertIn("yes/no", out)
        self.assertEqual(self.typed(), [])
        out = pc.pc_steps(["press ctrl+a"])
        self.assertIn("yes/no", out)

    def test_secret_files_are_refused_even_after_a_yes(self):
        for title in (".env - Notepad", "id_rsa - Notepad", "passwords.txt - Notepad", "server.pem - Notepad", "credentials.json - Notepad"):
            self.open(title)
            self.assertIn("secret", pc.pc_type("x", 400, 300).lower(), title)
            self.assertIn("secret", pc.pc_press("ctrl+a").lower(), title)
        self.assertEqual(self.typed(), [])
        self.assertEqual(self.confirm.asked, [])

    def test_looking_at_a_secret_file_is_paused_and_forgotten(self):
        self.open(".env - Notepad")
        self.assertIn("PAUSED", pc.pc_look())
        self.assertIsNotNone(sight.is_sensitive(".env - Notepad"))
        self.assertIsNone(sight.is_sensitive("notes.txt - Notepad"))

    def test_prompt_says_do_only_what_was_asked(self):
        from jarvis import config
        self.assertIn("do not press Enter", config.PC_PROMPT)


if __name__ == "__main__":
    unittest.main()
