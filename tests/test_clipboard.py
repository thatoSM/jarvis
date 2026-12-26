"""Clipboard tools: secret copies are never stored or read, history answers "10 minutes ago", privacy deletes it."""
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis import cliphistory, config, privacy
from jarvis import result as res
from jarvis.tools import ALL_TOOLS
from jarvis.tools.clipboard import copy_to_clipboard, read_clipboard


def clip(text, formats=(), app="notepad.exe", title="notes.txt - Notepad"):
    return text, list(formats), app, title


class ClipboardTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for p in (mock.patch.object(config, "DATA_DIR", Path(folder.name)), mock.patch.object(config, "CLIPBOARD_HISTORY", True),
                  mock.patch.object(config, "FORCE_OFFLINE", False), mock.patch("jarvis.offline.is_offline", return_value=False)):
            p.start()
            self.addCleanup(p.stop)
        cliphistory._skipped.clear()

    def test_secret_copies_are_never_stored_or_read(self):
        secrets = [
            clip("horse", formats=["ExcludeClipboardContentFromMonitorProcessing"]),
            clip("battery", formats=["CanIncludeInClipboardHistory=0"]),
            clip("staple", app="KeePassXC.exe"),
            clip("correct", title=".env - jarvis - Visual Studio Code"),
            clip("GEMINI_API_KEY=abc123"),
            clip("HOST=example\nPORT=8080"),
            clip("AIza" + "x" * 35),
            clip("Tr0ub4dor&3x"),
            clip("postgres://me:hunter2@db/app"),
        ]
        for c in secrets:
            with self.subTest(c=c):
                self.assertFalse(cliphistory.add(c))
                with mock.patch.object(cliphistory, "current", return_value=c):
                    out = read_clipboard()
                self.assertEqual(out.status, res.REFUSED)
                self.assertNotIn(c[0], out)
        self.assertFalse(cliphistory.path().exists())

    def test_ordinary_copies_are_kept(self):
        for text in ("Buy milk and bread", "https://example.org/a?b=1", "def add(a, b):\n    return a + b", "notes_2026.txt"):
            self.assertTrue(cliphistory.add(clip(text)), text)

    def test_a_secret_put_back_without_its_mark_is_still_refused(self):
        cliphistory.add(clip("plain words", app="Bitwarden.exe"))
        self.assertFalse(cliphistory.add(clip("plain words")))

    def test_ten_minutes_ago_and_the_list(self):
        now = time.time()
        for age, text in ((3600, "an hour old"), (610, "ten minutes old"), (5, "newest")):
            cliphistory.add(clip(text), now - age)
        self.assertIn("ten minutes old", read_clipboard(minutes_ago=10))
        listed = read_clipboard(history=True)
        self.assertLess(listed.index("newest"), listed.index("an hour old"))

    def test_old_copies_and_extra_ones_go(self):
        now = time.time()
        cliphistory.add(clip("yesterday"), now - cliphistory.KEEP_SECONDS - 1)
        for n in range(cliphistory.MAX_ITEMS + 5):
            cliphistory.add(clip(f"copy number {n}"), now)
        kept = [i["text"] for i in cliphistory.items(now)]
        self.assertEqual(len(kept), cliphistory.MAX_ITEMS)
        self.assertNotIn("yesterday", cliphistory.path().read_text(encoding="utf-8"))

    def test_switched_off_keeps_nothing_but_still_reads_now(self):
        with mock.patch.object(config, "CLIPBOARD_HISTORY", False), mock.patch.object(cliphistory, "current", return_value=clip("hello there")):
            self.assertFalse(cliphistory.add(clip("hello there")))
            self.assertIn("hello there", read_clipboard())
            self.assertEqual(read_clipboard(history=True).status, res.FAILED)

    def test_watcher_stores_only_on_a_change_and_retries_a_busy_clipboard(self):
        read = mock.Mock(side_effect=[None, clip("watched")])
        self.assertEqual(cliphistory.watch_once(1, lambda: 1, read), 1)
        self.assertEqual(cliphistory.watch_once(1, lambda: 2, read), 1)
        self.assertEqual(cliphistory.watch_once(1, lambda: 2, read), 2)
        self.assertEqual([i["text"] for i in cliphistory.items()], ["watched"])

    def test_privacy_page_clears_it(self):
        cliphistory.add(clip("remember me"))
        self.assertIn("clipboard", [s["key"] for s in privacy.listing() if not s["empty"]])
        self.assertEqual(privacy.delete("clipboard"), "Deleted.")
        self.assertEqual(cliphistory.items(), [])

    def test_tools_are_registered_and_never_claim_a_copy_that_failed(self):
        self.assertIn(read_clipboard, ALL_TOOLS)
        self.assertIn(copy_to_clipboard, ALL_TOOLS)
        self.assertEqual(copy_to_clipboard("words").status, res.FAILED)  # no clipboard under test
        with mock.patch.object(cliphistory, "put", return_value=True):
            self.assertEqual(copy_to_clipboard("words").status, res.OK)


if __name__ == "__main__":
    unittest.main()
