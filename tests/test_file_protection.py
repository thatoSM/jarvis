"""Deleting your text asks first (typing does not: it is not on the ASK FIRST list), and .env / key / password files are never touched."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("GEMINI_API_KEY", "test")

import test_pc_control as base  # noqa: E402
from jarvis import confirm, fastpc, fileguard, sight, voicetyping, winfocus  # noqa: E402
from jarvis.tools import pc  # noqa: E402


def notepad(title):
    return f'window "{title}"\n├── (400,300) edit "Text editor"  [action: type]\n'


class FileProtection(base.PcBase):
    def setUp(self):
        super().setUp()
        fileguard.forget()
        self.addCleanup(fileguard.forget)
        self.front = ""
        self.keys = base.fake_keyboard(self, lambda: self.front)  # also patches sight.foreground_title

    def open(self, title):
        self.front = title
        with open(self.screen_file, "w", encoding="utf-8") as f:
            f.write(notepad(title))
        pc.pc_look()

    def typed(self):
        return [c for c in self.calls() if c["tool"] in ("Type", "Shortcut")] + self.keys

    def test_new_empty_tab_is_typed_into_without_asking(self):
        self.open("Untitled - Notepad")
        pc.pc_type("hello", 400, 300)
        self.assertEqual(self.confirm.asked, [])
        self.assertEqual(len(self.typed()), 1)

    def test_typing_into_an_existing_document_does_not_ask(self):
        self.open("notes.txt - Notepad")
        pc.pc_type("hello", 400, 300)
        self.assertEqual(self.confirm.asked, [])
        self.assertEqual(len(self.typed()), 1)

    def test_wiping_an_existing_document_asks_naming_it_and_no_means_nothing(self):
        self.confirm.answer = False
        self.open("report.txt - Notepad")
        pc.pc_type("x", 400, 300, clear=True)
        self.assertIn("report.txt", self.confirm.asked[0])
        for keys in ("backspace", "ctrl+x", "delete"):
            self.confirm.asked.clear()
            confirm.begin_turn("again")
            pc.pc_press(keys)
            self.assertEqual(len(self.confirm.asked), 1, keys)
            self.assertIn("report.txt", self.confirm.asked[0])
        self.assertEqual(self.typed(), [])

    def test_keys_that_delete_nothing_do_not_ask(self):
        self.open("report.txt - Notepad")
        for keys in ("ctrl+a", "ctrl+v"):
            pc.pc_press(keys)
        self.assertEqual(self.confirm.asked, [])

    def select(self, text="all my work"):
        patcher = mock.patch.object(fastpc, "selected", lambda: text)
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_typing_or_pasting_over_selected_text_asks_and_no_means_nothing(self):
        self.confirm.answer = False
        self.open("report.txt - Notepad")
        self.select()
        for act in (lambda: pc.pc_type("x", 400, 300), lambda: pc.pc_type_window("Notepad", "x"), lambda: pc.pc_press("ctrl+v"),
                    lambda: pc.pc_press("shift+insert"), lambda: pc.pc_press("enter"), lambda: pc.pc_press("a")):
            self.confirm.asked.clear()
            confirm.begin_turn("write hello")
            act()
            self.assertEqual(len(self.confirm.asked), 1)
            self.assertIn('Replace the text you have selected in "report.txt - Notepad"?', self.confirm.asked[0])
        self.assertEqual(self.typed(), [])

    def test_yes_replaces_the_selected_text(self):
        self.open("report.txt - Notepad")
        self.select()
        pc.pc_press("ctrl+v")
        self.assertEqual(len(self.confirm.asked), 1)
        self.assertEqual(len(self.typed()), 1)

    def test_a_job_asks_before_replacing(self):
        self.confirm.answer = False
        self.open("report.txt - Notepad")
        self.select()
        self.assertEqual(pc.pc_steps(["press ctrl+v"]).reason, "user_no")
        self.assertIn("Replace the text you have selected", self.confirm.asked[0])
        self.assertEqual(self.typed(), [])

    def test_a_document_you_named_is_not_asked_about(self):
        self.open("report.txt - Notepad")
        self.select()
        confirm.begin_turn("replace everything in report dot txt with hello")
        pc.pc_press("ctrl+v")
        self.assertEqual(self.confirm.asked, [])
        self.assertFalse(fileguard.named("report.txt - Notepad", "write the sales report"))

    def test_when_windows_cannot_say_what_is_selected_it_asks(self):
        self.confirm.answer = False
        self.open("report.txt - Notepad")
        self.select(None)
        pc.pc_type("x", 400, 300)
        self.assertIn("cannot see", self.confirm.asked[0])
        self.assertEqual(self.typed(), [])

    def test_voice_typing_never_replaces_a_selection(self):
        self.open("report.txt - Notepad")
        self.select()
        with mock.patch.object(voicetyping.uia, "focused", lambda: {"password": False}), \
                mock.patch.object(voicetyping, "send") as send:
            self.assertIn("replace the text selected", str(voicetyping.type_text("hello")))
        send.assert_not_called()

    def test_a_secret_file_behind_another_window_stops_the_look(self):
        self.open("notes.txt - Notepad")
        with mock.patch.object(winfocus, "on_screen", lambda: [("notes.txt - Notepad", (0, 0, 500, 500), True),
                                                              (".env - Notepad", (300, 300, 900, 900), True)]):
            before = len(self.calls())
            self.assertIn("PAUSED", pc.pc_look())
            self.assertEqual(len(self.calls()), before)  # the screen was not even read
            self.assertIn("secret file", sight.picture_block("notes.txt - Notepad"))

    def test_only_a_secret_file_you_can_see_counts(self):
        front = ("Google - Chrome", (0, 0, 1000, 1000), True)
        hidden = (".env - Notepad", (100, 100, 900, 900), True)
        self.assertIsNone(fileguard.seen_secret([front, hidden]))
        self.assertEqual(fileguard.seen_secret([("overlay", (0, 0, 1000, 1000), False), hidden]), hidden[0])
        self.assertEqual(fileguard.seen_secret([front, ("passwords.txt - Notepad", (900, 0, 1400, 500), True)]), "passwords.txt - Notepad")
        for web_page in ("Password help - Chrome", "API tokens - Docs - Chrome", "process.env - MDN - Chrome"):
            self.assertIsNone(fileguard.seen_secret([(web_page, (0, 0, 500, 500), True)]), web_page)

    def test_keys_are_free_in_a_new_empty_tab_and_in_a_browser(self):
        self.open("Untitled - Notepad")
        pc.pc_press("ctrl+a")
        self.front = "Google - Chrome"
        pc.pc_press("backspace")
        self.assertEqual(self.confirm.asked, [])

    def test_a_job_asks_before_deleting(self):
        self.confirm.answer = False
        self.open("notes.txt - Notepad")
        self.assertEqual(pc.pc_steps(["press delete"]).reason, "user_no")
        self.assertEqual(len(self.confirm.asked), 1)
        self.assertEqual(self.typed(), [])

    def test_secret_files_are_refused_even_after_a_yes(self):
        for title in (".env - Notepad", "prod.env - Notepad", "id_rsa - Notepad", "passwords.txt - Notepad", "server.pem - Notepad", "credentials.json - Notepad"):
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
