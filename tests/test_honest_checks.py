"""The daily 30 and checkall must fail when nothing was really seen or done."""
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_commands  # noqa: F401  (imports jarvis the offline way)
from jarvis import checkall, daily30, testcleanup, winfocus


class FakeDesktop:
    def __init__(self, browser=True, changes=True):
        self.browser, self.changes, self.text, self.opened = browser, changes, "", False

    def show(self, text):
        self.text = text
        return True

    def hide(self):
        pass

    def browser_open(self):
        return self.browser

    def open_own_window(self, folder):
        self.opened = True
        return True

    def cleanup(self, opened):
        self.cleaned = set(opened)
        return ["Untitled - Notepad"], []

    def focus_browser(self):
        return True

    def title(self):
        return "Daily30 tab test - Google Chrome"

    def title_changes(self, before):
        return self.changes


def rows(result, group):
    return [r for r in result["rows"] if r["group"] == group]


def run(desktop, brain, offline=False):
    from jarvis import localextra, sight
    with mock.patch.object(localextra, "send_keys", lambda combo: None), mock.patch.object(sight, "foreground_title", lambda: "x - Google Chrome"), \
            mock.patch.object(daily30.apps, "subprocess"), mock.patch.object(daily30.apps, "webbrowser"), mock.patch.object(localextra, "subprocess"):
        return daily30.run(dry=False, offline=offline, brain=brain, screen=lambda: brain(""), pause=lambda s: None, desktop=desktop)


class HonestDaily30(unittest.TestCase):
    def test_a_fallback_that_never_saw_the_screen_fails(self):
        result = run(FakeDesktop(), lambda text: "I can't look at your screen or use your PC offline.")
        self.assertEqual([r["ok"] for r in rows(result, "screen")], [False] * 3)

    def test_the_number_on_the_window_passes(self):
        desktop = FakeDesktop()

        def brain(text):
            numbers = re.findall(r"\d+", desktop.text)
            if "question" in desktop.text:
                return f"It says what is {numbers[0]} + {numbers[1]}, the answer is {int(numbers[0]) + int(numbers[1])}."
            return f"It shows number {numbers[0]}."
        self.assertEqual([r["ok"] for r in rows(run(desktop, brain), "screen")], [True] * 3)

    def test_a_tab_that_did_not_change_fails(self):
        result = run(FakeDesktop(changes=False), lambda text: "")
        self.assertEqual([r["ok"] for r in rows(result, "tabs")], [False] * 4)

    def test_offline_without_a_browser_skips_tabs(self):
        desktop = FakeDesktop(browser=False)
        result = run(desktop, lambda text: "", offline=True)
        self.assertEqual([r["ok"] for r in rows(result, "tabs")], [None] * 4)
        self.assertFalse(desktop.opened)


    def test_cleanup_runs_after_ctrl_c(self):
        desktop = FakeDesktop()

        def brain(text):
            raise KeyboardInterrupt
        with self.assertRaises(KeyboardInterrupt):
            run(desktop, brain)
        self.assertIn("notepad", desktop.cleaned)


class Cleanup(unittest.TestCase):
    def snapshot(self, before, after, old_tabs=()):
        now, closed = list(before), []

        def close(hwnd):
            closed.append(hwnd)
            now[:] = [w for w in now if w[0] != hwnd]
        snap = testcleanup.Snapshot(windows=lambda: list(now), saved_tabs=lambda: set(old_tabs), close=close, wait=lambda s: None)
        now[:] = after
        return snap, closed

    def test_an_app_that_was_already_open_is_left_alone(self):
        mine = (1, "shopping.txt - Notepad", "Notepad")
        snap, closed = self.snapshot([mine], [mine, (2, "Calculator", "ApplicationFrameWindow"), (3, "Downloads", "CabinetWClass")])
        done, left = snap.cleanup({"notepad", "calculator", "folder"})
        self.assertEqual(sorted(closed), [2, 3])
        self.assertTrue(any("open notepad" in line for line in left), left)

    def test_unsaved_or_unclear_windows_stay(self):
        snap, closed = self.snapshot([], [(2, "*Untitled - Notepad", "Notepad"), (3, "Chat - Teams", "X"), (4, "YouTube - Google Chrome", "Chrome_WidgetWin_1")])
        _done, left = snap.cleanup({"notepad"}, browser_window=4)
        self.assertEqual(closed, [4])
        self.assertEqual(len(left), 2)

    def test_restored_notepad_tabs_keep_notepad_open(self):
        snap, closed = self.snapshot([], [(2, "Untitled - Notepad", "Notepad")], old_tabs={"a.bin"})
        snap.cleanup({"notepad"})
        self.assertEqual(closed, [])


class Browsers(unittest.TestCase):
    def test_titles(self):
        for title in ("New tab - Google Chrome", "News - Microsoft\u200b Edge", "Docs — Mozilla Firefox"):
            self.assertTrue(winfocus.is_browser(title), title)
        for title in ("Knowledge", "notes.txt - Notepad", ""):
            self.assertFalse(winfocus.is_browser(title), title)


class CheckallReason(unittest.TestCase):
    def test_says_which_app_to_close(self):
        def refuse(argv):
            print("Close these first, I only close windows I opened myself: notepad.exe")
            return 2
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(checkall.config, "DATA_DIR", Path(folder)), \
                mock.patch.object(checkall.sys, "platform", "win32"), mock.patch("jarvis.pcbench.run.main", refuse):
            result = checkall.check_pc({}, lambda *a: None)
        self.assertEqual(result.status, checkall.SKIP)
        self.assertIn("notepad.exe", result.reason)


if __name__ == "__main__":
    unittest.main()
