"""Item 5: after every PC step the code checks that the screen really changed, retries once when that is safe,
and never lets the final answer claim success when the check failed. Offline: a fake Windows-MCP server."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("GEMINI_API_KEY", "test")

import test_pc_control as base  # noqa: E402
from test_pc_control import AFTER, SCREEN  # noqa: E402
from jarvis import confirm, verify  # noqa: E402
from jarvis.tools import pc  # noqa: E402

LINK = SCREEN + '├── (650,500) hyperlink "Read more"  [action: click]\n'
TOGGLE = SCREEN + '├── (900,100) button "Wi-Fi"  [action: click]  [toggle:off]\n'


class Verify(base.PcBase):  # PcBase, not PcSpeed: a subclass would run all of PcSpeed's tests a second time
    STATE = True

    def set_screen(self, text):
        with open(self.screen_file, "w", encoding="utf-8") as f:
            f.write(text)

    def tools(self):
        return [c["tool"] for c in self.calls()]

    def setUp(self):
        super().setUp()
        from jarvis import stopflag
        stopflag.clear()
        stopflag.begin_task()
        self.addCleanup(stopflag.clear)
        verify.reset()
        # WHY: on Windows these tests saw the REAL screen (clock, cursor) "change" and pass the check by accident (CI run 50917035240)
        no_picture = mock.patch.object(pc, "_grab_sig", lambda: None)
        no_picture.start()
        self.addCleanup(no_picture.stop)
        for name, value in (("PC_VERIFY", True), ("PC_VERIFY_WAIT", 0.01)):
            patcher = mock.patch.object(pc.config, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def count(self, tool):
        return self.tools().count(tool)

    # ----- clicks -----
    def test_click_that_changes_the_screen_is_verified_once(self):
        self.look()
        original = pc._do_click

        def click_then_change(*a):
            r = original(*a)
            self.set_screen(AFTER)
            return r
        with mock.patch.object(pc, "_do_click", click_then_change):
            out = pc.pc_click(650, 400)
        self.assertIn("Check: VERIFIED", out)
        self.assertIn("New message", out)
        self.assertEqual(self.count("Click"), 1)
        self.assertEqual(verify.correction("Done, it is open."), "")

    def test_slow_redraw_is_caught_by_waiting_without_clicking_again(self):
        self.look()
        original = pc._do_click

        def click(*a):
            return original(*a)  # the page redraws only later, while we wait
        real_sleep = pc.time.sleep

        def sleep(sec):
            if sec == 0.01:
                self.set_screen(AFTER)
            real_sleep(min(sec, 0.01))
        with mock.patch.object(pc, "_do_click", click), mock.patch.object(pc.time, "sleep", sleep):
            out = pc.pc_click(650, 400)
        self.assertIn("VERIFIED after waiting", out)
        self.assertEqual(self.count("Click"), 1)

    def test_unchanged_link_click_is_not_pressed_again_and_is_reported_honestly(self):
        self.set_screen(LINK)
        self.look()
        out = pc.pc_click(650, 500)  # the fake screen never changes
        self.assertEqual(self.count("Click"), 1)  # never a second press by himself, not even on a link
        self.assertIn("Check: NOT VERIFIED", out)
        self.assertIn("Do NOT tell the user it worked", out)
        self.assertIn("Do NOT click the same thing again", out)

    def test_the_model_cannot_press_it_twice_either(self):
        """29 December, step "drawn": Launch showed nothing, then the same spot was pressed again."""
        from jarvis import confirm
        confirm.begin_turn("In Canvas Studio, click the Launch button.")
        self.look()
        pc.pc_click(650, 400)
        again = pc.pc_click(652, 401)
        self.assertEqual(self.count("Click"), 1)
        self.assertIn("did NOT press it again", again)
        self.assertEqual(again.say, "I pressed it once, but I can't see a result.")

    def test_you_can_ask_for_it_twice(self):
        from jarvis import confirm
        confirm.begin_turn("Click Open twice.")
        self.look()
        pc.pc_click(650, 400)
        pc.pc_click(650, 400)
        self.assertEqual(self.count("Click"), 2)

    def test_a_button_is_never_clicked_a_second_time(self):
        """Found by the Windows benchmark: a Calculator key changes nothing in the screen list, and the retry typed every digit twice."""
        self.look()
        out = pc.pc_click(650, 400)  # "Open", a button, on a screen that never changes
        self.assertEqual(self.count("Click"), 1)
        self.assertIn("Check: NOT VERIFIED", out)
        self.assertIn("Do NOT click the same thing again", out)
        self.assertNotIn("clicking once more", out)

    def test_risky_click_is_never_repeated(self):
        self.look()
        out = pc.pc_click(600, 400)  # "Send": approved yes, still never clicked twice
        self.assertEqual(self.count("Click"), 1)
        self.assertIn("NOT VERIFIED", out)
        self.assertNotIn("clicking once more", out)

    def test_toggle_and_double_click_are_never_repeated(self):
        self.set_screen(TOGGLE)
        self.look()
        pc.pc_click(900, 100)
        self.assertEqual(self.count("Click"), 1)
        self.look()
        pc.pc_click(650, 400, double=True)
        self.assertEqual(self.count("Click"), 2)  # one server call each: no retry after either

    def test_second_failure_in_a_request_says_stop(self):
        self.look()
        first = pc.pc_click(650, 400)
        self.assertIn("Try ONE different route", first)
        second = pc.pc_press("tab")
        self.assertIn("STOP and tell the user honestly", second)

    # ----- typing and keys -----
    def test_typed_words_on_screen_count_as_proof(self):
        self.look()
        self.set_screen(SCREEN.replace('"Search"', '"Search hello world"'))
        out = pc.pc_type("hello world", 300, 200)
        self.assertIn("Check: VERIFIED", out)

    def test_typing_that_shows_nothing_is_not_repeated_and_not_claimed(self):
        self.look()
        out = pc.pc_type("hello world", 300, 200)
        self.assertEqual(self.count("Type"), 1)  # typing twice would duplicate the text
        self.assertIn("the typed words did not appear", out)
        self.assertIn("NOT VERIFIED", out)

    def test_keys_that_change_nothing_visible_are_not_checked(self):
        self.look()
        out = pc.pc_press("ctrl+c")
        self.assertNotIn("Check:", out)
        self.assertEqual(verify.correction("Copied."), "")

    def test_key_that_changes_the_screen_is_verified(self):
        self.look()
        self.set_screen(AFTER)
        self.assertIn("Check: VERIFIED", pc.pc_press("ctrl+t"))

    # ----- batches -----
    def test_batch_that_changes_nothing_is_not_verified(self):
        self.look()
        out = pc.pc_steps(["press ctrl+l", "type Address and search bar: example.com"])
        self.assertIn("All 2 steps done", out)
        self.assertIn("NOT VERIFIED", out)

    def test_batch_ending_in_a_click_is_verified_and_not_repeated_when_the_page_changes(self):
        self.look()
        original = pc._do_click

        def click_then_change(*a):
            r = original(*a)
            self.set_screen(AFTER)
            return r
        with mock.patch.object(pc, "_do_click", click_then_change):
            out = pc.pc_steps(["press ctrl+t", "click Open"])
        self.assertIn("Check: VERIFIED", out)
        self.assertEqual(self.count("Click"), 1)

    def test_batch_with_an_unchanged_final_link_click_presses_it_once(self):
        self.set_screen(LINK)
        self.look()
        out = pc.pc_steps(["press ctrl+t", "click Read more"])
        self.assertEqual(self.count("Click"), 1)
        self.assertIn("NOT VERIFIED", out)

    def test_batch_that_changes_the_screen_is_verified(self):
        self.look()
        self.set_screen(AFTER)
        self.assertIn("Check: VERIFIED", pc.pc_steps(["press ctrl+l", "scroll down 2"]))

    def test_batch_of_waits_only_is_not_checked(self):
        self.look()
        self.assertNotIn("Check:", pc.pc_steps(["wait 1"]))

    # ----- switches and edge cases -----
    def test_check_can_be_switched_off(self):
        self.look()
        with mock.patch.object(pc.config, "PC_VERIFY", False):
            self.assertNotIn("Check:", pc.pc_click(650, 400))
        self.assertEqual(self.count("Click"), 1)

    def test_stopped_task_is_not_checked_or_retried(self):
        from jarvis import stopflag
        self.look()
        stopflag.request_stop("voice")
        out = pc.pc_click(650, 400)
        self.assertIn("STOPPED", out)
        self.assertNotIn("Check:", out)
        self.assertEqual(self.count("Click"), 0)

    def test_empty_screen_list_says_cannot_tell(self):
        self.set_screen("")
        self.look()
        self.assertIn("cannot tell", pc.pc_press("ctrl+t"))

    # ----- the final answer -----
    def test_overconfident_answer_gets_the_honest_correction(self):
        self.look()
        pc.pc_click(650, 400)
        fix = verify.correction("Done, I opened it.")
        self.assertIn("could not confirm", fix)
        self.assertIn("click", fix)
        self.assertEqual(verify.correction("Sorry, that did not work."), "")  # already honest
        self.assertEqual(verify.correction("I couldn't open it."), "")

    def test_a_later_success_clears_the_failure_and_a_new_request_resets_it(self):
        self.look()
        pc.pc_click(650, 400)
        self.set_screen(AFTER)
        pc.pc_press("ctrl+t")
        self.assertEqual(verify.correction("Done."), "")
        verify.record(False, "x")
        confirm.begin_turn("next request")
        self.assertEqual(verify.correction("Done."), "")


class BrainAnswer(unittest.TestCase):
    def test_brain_appends_and_speaks_the_correction(self):
        from jarvis import brain as brain_mod
        verify.record(False, "click: the screen showed no change")
        self.addCleanup(verify.reset)

        class Backend:
            name = "gemini"

            def ask(self, text, on_sentence=None, timings=None):
                return "All done, it is open."

            def load_history(self):
                pass
        b = brain_mod.Brain.__new__(brain_mod.Brain)
        b.backends, b.active, b.timings, b.down = [Backend()], "gemini", {}, {}
        b.notice = lambda *_a: None
        spoken = []
        with mock.patch.object(brain_mod.memory, "save_message"), mock.patch.object(brain_mod.Brain, "_refresh_mode", lambda self: None), \
                mock.patch.object(brain_mod.Brain, "_is_down", lambda self, n: False):
            answer = b._ask("open it", spoken.append, [])
        self.assertIn("could not confirm", answer)
        self.assertEqual(len(spoken), 1)  # the correction is spoken too, not only written


if __name__ == "__main__":
    unittest.main()
