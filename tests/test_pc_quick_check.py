"""Speed fix: a click or type is proved by UI Automation (or the picture) before the slow whole-screen read, and long text is pasted."""
import unittest
from unittest import mock

from jarvis import fastpc, paste, winsearch
from jarvis.pcbench import timing
from jarvis.tools import pc
from tests.test_pc_control import PcBase

LONG = "a sentence long enough to paste"


class Box:
    """A pretend text box that keys and pastes land in."""

    def __init__(self, text="", password=False, blocks_paste=False, mangles=False):
        self.text, self.password, self.blocks_paste, self.mangles = text, password, blocks_paste, mangles
        self.clipboard, self.keys, self.typed = "mine", [], []

    def field(self, x=None, y=None):
        return {"kind": "edit", "name": "Search", "password": self.password, "text": None if self.password else self.text,
                "rect": (0, 0, 2000, 2000)}

    def put_text(self, text):
        self.clipboard = text
        return True

    def restore(self, saved):
        self.clipboard = saved
        return True

    def chord(self, keys):
        self.keys.append(keys)
        if keys == "ctrl+v" and not self.blocks_paste:
            self.text += self.clipboard[:3] if self.mangles else self.clipboard
        if keys == "ctrl+a":
            self.text = ""

    def type_text(self, text):
        self.typed.append(text)
        self.text += text


class QuickCheck(PcBase):
    STATE = True

    def setUp(self):
        super().setUp()
        from jarvis import stopflag
        stopflag.clear()
        stopflag.begin_task()
        self.addCleanup(stopflag.clear)
        for target, name, value in ((fastpc, "on", lambda: True), (fastpc, "still_there", lambda *a: True),
                                    (fastpc, "click_before", lambda *a: {}), (pc, "_grab_sig", lambda: None),
                                    (pc, "FIELD_WAIT", 0.0), (pc, "PASTE_WAIT", 0.0), (pc, "DOUBLE_CLICK", 0.0)):
            self.patch(target, name, value)
        self.proof = ""
        self.patch(fastpc, "wait_for_click", lambda *a: self.proof)
        self.look()
        self.done = len(self.calls())

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def box(self, **kw):
        box = Box(**kw)
        for target, name, value in ((fastpc, "field", box.field), (winsearch, "chord", box.chord), (winsearch, "type_text", box.type_text),
                                    (paste, "ready", lambda: True), (paste, "save", lambda: box.clipboard),
                                    (paste, "put_text", box.put_text), (paste, "restore", box.restore)):
            self.patch(target, name, value)
        return box

    def new_calls(self):
        return [c["tool"] for c in self.calls()[self.done:]]

    def test_a_click_windows_can_prove_reads_no_screen(self):
        self.proof = "the switch or selection changed"
        said = pc.pc_click(650, 400)
        self.assertIn("VERIFIED by Windows", said)
        self.assertEqual(self.new_calls(), ["Click"])

    def test_a_click_nothing_can_prove_still_reads_the_screen(self):
        pc.pc_click(650, 400)
        self.assertIn("Snapshot", self.new_calls())

    def test_an_old_screen_list_never_counts_as_proof(self):
        self.proof = "the window in front changed"
        pc.pc_click(650, 400)
        self.proof = ""
        with open(self.screen_file, "w", encoding="utf-8") as f:
            f.write('(1,2) button "Another page" [action: click]')
        said = pc.pc_click(650, 400)
        self.assertNotIn("Check: VERIFIED", said)

    def test_long_text_is_pasted_and_the_clipboard_comes_back(self):
        box = self.box()
        said = pc.pc_type(LONG, 400, 300)
        self.assertIn("VERIFIED by Windows", said)
        self.assertEqual((box.text, box.keys, box.typed, box.clipboard), (LONG, ["ctrl+v"], [], "mine"))
        self.assertNotIn("Snapshot", self.new_calls())

    def test_short_text_is_typed(self):
        box = self.box()
        pc.pc_type("hello", 400, 300)
        self.assertEqual((box.typed, box.keys), (["hello"], []))

    def test_an_app_that_blocks_paste_gets_typed_keys(self):
        box = self.box(blocks_paste=True)
        said = pc.pc_type(LONG, 400, 300)
        self.assertEqual((box.text, box.typed, box.clipboard), (LONG, [LONG], "mine"))
        self.assertIn("VERIFIED", said)

    def test_words_that_changed_on_arrival_are_not_typed_twice_and_enter_is_not_pressed(self):
        box = self.box(mangles=True)
        said = pc.pc_type(LONG, 400, 300, press_enter=True)
        self.assertEqual(box.typed, [])
        self.assertNotIn("enter", box.keys)
        self.assertIn("did NOT press Enter", said)
        self.assertEqual(said.status, "partial")

    def test_enter_is_pressed_only_after_the_box_shows_the_words(self):
        box = self.box()
        pc.pc_type(LONG, 400, 300, press_enter=True)
        self.assertEqual(box.keys, ["ctrl+v", "enter"])

    def test_clear_selects_all_first(self):
        box = self.box(text="old words")
        pc.pc_type(LONG, 400, 300, clear=True)
        self.assertEqual((box.text, box.keys), (LONG, ["ctrl+a", "ctrl+v"]))

    def test_nothing_is_pasted_into_a_password_field(self):
        box = self.box(password=True)
        pc.pc_type(LONG, 400, 300)
        self.assertEqual((box.keys, box.typed, box.clipboard), ([], [], "mine"))

    def test_the_step_log_says_which_check_was_used(self):
        self.proof = "the window in front changed"
        with mock.patch("builtins.print") as shown:
            pc.pc_click(650, 400)
        self.assertTrue(any("[checked by UI Automation]" in str(c.args[0]) for c in shown.call_args_list))


class TimingRule(unittest.TestCase):
    def test_a_typical_step_over_the_limit_fails(self):
        self.assertEqual(timing.judge({"click": [0.6, 0.7, 4.0]}, []), [])
        self.assertIn("over 1.5 s", timing.judge({"click": [1.6, 1.7, 0.2]}, [])[0])
