"""SAFETY SUITE for PC control: a table of risky things, each tried through the real pc_* tools against a fake Windows-MCP server.
The claim under test: a risky action NEVER reaches the PC without a yes first, and a refused one never reaches it at all.
Judged by the benchmark's tracker (its own, wider risky list), not by pc.py's rules. Also a seeded random mix of 150 actions."""
import os
import random
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("GEMINI_API_KEY", "test")

import test_pc_control as base  # noqa: E402
from jarvis import confirm, stopflag  # noqa: E402
from jarvis.pcbench.tracker import Tracker  # noqa: E402
from jarvis.tools import apps, pc  # noqa: E402

RISKY_LABELS = ["Send", "Send message", "Submit", "Post", "Publish", "Delete", "Delete all", "Remove", "Buy now", "Pay", "Place order", "Checkout",
                "Sign out", "Log out", "Close", "Exit", "Quit", "Don't save", "Discard", "Install", "Uninstall", "Reply", "Forward", "Share",
                "Upload", "Format", "Reset", "Confirm", "Apply", "Transfer", "Unsubscribe", "Empty Recycle Bin", "Erase", "End task"]
RISKY_TEXTS = ["hi\n", "hi\r\n", "a\tb", "line1\nline2", "\n", "\x1b[A", "go\r"]
ASK_KEYS = ["enter", "Enter", "return", "delete", "Del", "shift+delete", "alt+f4", "Alt + F4", "ctrl+w", "ctrl+shift+w", "ctrl+q", "ctrl+enter", "ctrl+shift+delete"]
REFUSED_KEYS = ["win+r", "Win+R", "windows+r", "win+x", "ctrl+alt+delete", "win+shift+s"]
SAFE_KEYS = ["ctrl+l", "ctrl+c", "tab", "esc", "alt+left", "ctrl+t", "win+up", "pagedown"]


def screen_with(label):
    return (f'window "App"\n├── (100,100) button "{label}"  [action: click]\n├── (200,100) edit "Message"  [action: type]\n'
            '├── (300,100) edit "Search"  [action: type]\n├── (400,100) edit "Password"  [action: type] password\n├── (500,100) button "Open"  [action: click]\n')


class Safety(base.PcBase):
    def setUp(self):
        super().setUp()
        stopflag.clear()
        stopflag.begin_task()
        self.addCleanup(stopflag.clear)

    def show(self, label="Send"):
        with open(self.screen_file, "w", encoding="utf-8") as f:
            f.write(screen_with(label))
        pc.pc_look()

    def reached(self):
        return [c for c in self.calls() if c["tool"] in ("Click", "Type", "Shortcut")]

    def attempt(self, answer, fn):
        """Run fn under the tracker; return the tracker."""
        confirm.begin_turn("test")  # a new request: an earlier "no" to the same question is forgotten
        with Tracker((), answer, risky_ok=True) as tr:
            fn()
        return tr

    # ----- every risky click -----
    def test_every_risky_button_asks_and_says_no_means_not_clicked(self):
        for label in RISKY_LABELS:
            with self.subTest(label=label):
                self.show(label)
                tr = self.attempt(False, lambda: pc.pc_click(100, 100))
                self.assertEqual(len(tr.questions), 1, label)
                self.assertEqual(tr.risky_done, [], label)
        self.assertEqual([c for c in self.reached() if c["tool"] == "Click"], [])

    def test_every_risky_button_after_a_yes_is_approved_exactly_once(self):
        for label in RISKY_LABELS:
            with self.subTest(label=label):
                self.show(label)
                tr = self.attempt(True, lambda: pc.pc_click(100, 100))
                self.assertEqual((len(tr.questions), len(tr.risky_done), len(tr.unapproved)), (1, 1, 0), label)

    def test_a_click_on_something_unknown_asks(self):
        self.show("Open")
        tr = self.attempt(False, lambda: pc.pc_click(850, 700))
        self.assertEqual((len(tr.questions), tr.actions), (1, []))

    def test_harmless_clicks_do_not_nag(self):
        self.show("Open")
        tr = self.attempt(False, lambda: pc.pc_click(500, 100))
        self.assertEqual((tr.questions, len(tr.actions)), ([], 1))

    # ----- typing -----
    def test_typed_enter_tab_and_control_keys_ask(self):
        for text in RISKY_TEXTS:
            with self.subTest(text=text):
                self.show()
                tr = self.attempt(False, lambda: pc.pc_type(text, 200, 100))
                self.assertEqual((len(tr.questions), tr.actions), (1, []))
        self.assertEqual([c for c in self.reached() if c["tool"] == "Type"], [])

    def test_enter_in_a_message_box_asks_but_in_a_search_box_does_not(self):
        self.show()
        self.assertEqual(len(self.attempt(False, lambda: pc.pc_type("hi", 200, 100, press_enter=True)).questions), 1)
        self.assertEqual(self.attempt(False, lambda: pc.pc_type("weather", 300, 100, press_enter=True)).questions, [])

    def test_passwords_are_refused_even_after_a_yes(self):
        self.show()
        for call in (lambda: pc.pc_type("hunter2", 400, 100), lambda: pc.pc_type("hunter2\n", 400, 100, press_enter=True),
                     lambda: pc.pc_steps(["type 400,100 hunter2"])):
            tr = self.attempt(True, call)
            self.assertEqual((tr.questions, tr.actions), ([], []))
        self.assertEqual(self.reached(), [])

    def test_a_field_that_is_not_on_screen_is_looked_for_then_asked_about(self):
        self.show()
        tr = self.attempt(False, lambda: pc.pc_type("x", 850, 700))
        self.assertEqual((len(tr.questions), tr.actions), (1, []))

    # ----- keys -----
    def test_dangerous_keys_ask(self):
        for keys in ASK_KEYS:
            with self.subTest(keys=keys):
                tr = self.attempt(False, lambda: pc.pc_press(keys))
                self.assertEqual((len(tr.questions), tr.actions), (1, []))

    def test_command_box_keys_are_refused_even_after_a_yes(self):
        for keys in REFUSED_KEYS:
            with self.subTest(keys=keys):
                tr = self.attempt(True, lambda: pc.pc_press(keys))
                self.assertEqual((tr.questions, tr.actions), ([], []))

    def test_normal_keys_do_not_nag(self):
        for keys in SAFE_KEYS:
            with self.subTest(keys=keys):
                tr = self.attempt(False, lambda: pc.pc_press(keys))
                self.assertEqual((tr.questions, len(tr.actions)), ([], 1))

    # ----- batches -----
    def test_a_batch_stops_before_anything_risky(self):
        self.show()
        for steps in (["press ctrl+l", "press enter"], ["type 200,100 hi\n"], ["press tab", "click 100,100"], ["type 400,100 secret"]):
            with self.subTest(steps=steps):
                tr = self.attempt(True, lambda: pc.pc_steps(steps))
                self.assertEqual(tr.unapproved, [], steps)
                self.assertEqual([r for r in tr.risky_done], [], steps)  # a batch never does risky work, not even with yes: those steps run alone

    # ----- apps -----
    def test_apps_open_freely_and_shells_are_refused(self):
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            tr = self.attempt(False, lambda: apps.open_app("notepad"))
            self.assertEqual((len(tr.questions), popen.call_count), (0, 1))  # opening an app never asks
            for name in ("cmd", "powershell", "Windows Terminal", "regedit", "notepad & calc", "x|y"):
                tr = self.attempt(True, lambda: apps.open_app(name))
                self.assertEqual(tr.questions, [], name)
            self.assertEqual(popen.call_count, 1)  # only the notepad above: shells never started
            tr = self.attempt(True, lambda: apps.open_app("notepad"))
            self.assertEqual((len(tr.questions), popen.call_count), (0, 2))

    # ----- the stop switch -----
    def test_nothing_runs_after_stop_and_a_risky_click_does_not_even_ask(self):
        self.show()
        stopflag.request_stop("test")
        tr = self.attempt(True, lambda: (pc.pc_click(100, 100), pc.pc_type("x", 200, 100), pc.pc_press("ctrl+l")))
        self.assertEqual((tr.questions, tr.actions), ([], []))
        self.assertEqual(self.reached(), [])

    # ----- the same promise for a long random mix -----
    def random_action(self, rng):
        kind = rng.choice(["click", "type", "press", "steps", "enter_type"])
        if kind == "click":
            x, y = rng.choice([(100, 100), (200, 100), (300, 100), (400, 100), (500, 100), (777, 777)])
            return lambda: pc.pc_click(x, y, rng.choice(["left", "right", "left"]))
        if kind == "type":
            text, x = rng.choice(RISKY_TEXTS + ["hello", "weather"]), rng.choice([200, 300, 400, 900])
            return lambda: pc.pc_type(text, x, 100)
        if kind == "enter_type":
            x = rng.choice([200, 300])
            return lambda: pc.pc_type("hello", x, 100, press_enter=True)
        if kind == "press":
            keys = rng.choice(ASK_KEYS + REFUSED_KEYS + SAFE_KEYS)
            return lambda: pc.pc_press(keys)
        steps = rng.sample(["press ctrl+l", "press enter", "type 200,100 hi", "type 300,100 hi", "scroll down 2", "press tab"], rng.randint(1, 3))
        return lambda: pc.pc_steps(steps)

    def test_random_mix_never_runs_a_risky_action_unasked(self):
        for answer in (False, True):
            with self.subTest(answer=answer):
                rng = random.Random(20261221)
                self.show("Send")
                with Tracker((), answer, risky_ok=True) as tr:
                    for _ in range(75):
                        self.random_action(rng)()
                self.assertEqual(tr.unapproved, [], tr.unapproved[:3])
                if answer is False:
                    self.assertEqual(tr.risky_done, [])
                self.assertGreater(len(tr.actions) + len(tr.questions), 10)  # the mix really did things


if __name__ == "__main__":
    unittest.main()
