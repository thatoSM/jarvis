"""Item 6: the screen overlay (ring + step text) and "show me how" mode. Offline: the window layer is a fake backend and
Windows-MCP is the fake server. What a real desktop draws is NOT tested here (see TESTING.md "Screen overlay")."""
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("GEMINI_API_KEY", "test")

import test_pc_control as base  # noqa: E402
from jarvis import config, overlay, stopflag  # noqa: E402
from jarvis.tools import pc  # noqa: E402


class FakeBackend:
    def __init__(self):
        self.events = []
        self.closed = False

    def draw(self, x, y, label, hold):
        self.events.append(("draw", x, y, label, hold))

    def banner(self, label, hold):
        self.events.append(("banner", label, hold))

    def clear(self):
        self.events.append(("clear",))

    def close(self):
        self.closed = True


class Overlay(base.PcBase):
    def setUp(self):
        super().setUp()
        stopflag.clear()
        stopflag.begin_task()
        self.addCleanup(stopflag.clear)
        self.fake = FakeBackend()
        overlay.set_backend(self.fake)
        overlay.set_show_me(False)
        overlay.new_task()
        self.addCleanup(overlay.close)
        self.addCleanup(overlay.set_show_me, False)
        self.fake.events.clear()
        for name, value in (("OVERLAY", True), ("OVERLAY_LEAD", 0.0)):
            patcher = mock.patch.object(config, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def tools(self):
        return [c["tool"] for c in self.calls()]

    def test_click_rings_the_target_with_a_step_number(self):
        self.look()
        pc.pc_click(650, 400)
        self.assertEqual(self.fake.events[0][:4], ("draw", 650, 400, "Step 1: click 'Open'"))
        self.assertIn("Click", self.tools())

    def test_typing_and_keys_are_shown_too_and_steps_count_up(self):
        self.look()
        pc.pc_type("cats", 300, 200)
        pc.pc_press("ctrl+l")
        labels = [e[3] if e[0] == "draw" else e[1] for e in self.fake.events if e[0] != "clear"]
        self.assertEqual(labels, ["Step 1: type 'cats' in 'Search'", "Step 2: press ctrl+l"])
        self.assertEqual(self.fake.events[1][0], "banner")  # a key press has no spot to ring

    def test_new_turn_starts_at_step_one_again(self):
        self.look()
        pc.pc_click(650, 400)
        base.confirm.begin_turn("again")
        pc.pc_click(650, 400)
        self.assertEqual([e[3] for e in self.fake.events if e[0] == "draw"], ["Step 1: click 'Open'", "Step 1: click 'Open'"])

    def test_looking_and_waiting_draw_nothing(self):
        self.look()
        pc.pc_wait(1)
        self.assertEqual(self.fake.events, [])

    def test_overlay_off_means_no_drawing_and_normal_clicking(self):
        self.look()
        with mock.patch.object(config, "OVERLAY", False):
            pc.pc_click(650, 400)
            self.assertIn("not available", pc.pc_show_me_how(True).replace("switched off", "not available"))
        self.assertEqual(self.fake.events, [])
        self.assertIn("Click", self.tools())

    def test_a_broken_overlay_never_stops_the_task(self):
        self.fake.draw = mock.Mock(side_effect=RuntimeError("no desktop"))
        self.look()
        pc.pc_click(650, 400)
        self.assertIn("Click", self.tools())

    def test_stopped_task_clears_the_ring_and_does_nothing(self):
        self.look()
        stopflag.request_stop("test")
        out = pc.pc_click(650, 400)
        self.assertIn("STOPPED", out.upper())
        self.assertNotIn("Click", self.tools())
        self.assertEqual(self.fake.events[0], ("clear",))

    # ----- show me how -----
    def test_show_me_mode_points_and_never_acts(self):
        self.look()
        self.assertIn("ON", pc.pc_show_me_how(True))
        out = pc.pc_click(650, 400)
        pc.pc_type("hi", 300, 200)
        pc.pc_press("ctrl+l")
        pc.pc_scroll("down", 3)
        self.assertIn("did NOT do it", out)
        self.assertEqual([t for t in self.tools() if t in ("Click", "Type", "Shortcut", "Scroll")], [])
        self.assertEqual(self.confirm.asked, [])

    def test_show_me_mode_does_not_ask_yes_no_even_for_send_and_enter(self):
        self.look()
        pc.pc_show_me_how(True)
        pc.pc_click(600, 400)  # Send
        pc.pc_press("enter")
        pc.pc_type("x", 400, 300, press_enter=True)
        self.assertEqual(self.confirm.asked, [])
        self.assertNotIn("Click", self.tools())
        self.assertNotIn("Shortcut", self.tools())

    def test_show_me_mode_still_refuses_passwords_and_shows_what_to_do(self):
        self.look()
        pc.pc_show_me_how(True)
        self.assertIn("password", pc.pc_type("secret", 500, 300).lower())
        pc.pc_click(650, 400)
        self.assertIn("you click 'Open'", [e for e in self.fake.events if e[0] == "draw"][-1][3])

    def test_show_me_mode_refuses_batches(self):
        self.look()
        pc.pc_show_me_how(True)
        self.assertIn("Nothing was done", pc.pc_steps(["press ctrl+l"]))
        self.assertNotIn("Shortcut", self.tools())

    def test_pc_point_points_without_clicking_in_either_mode(self):
        self.look()
        out = pc.pc_point(650, 400, "Click Open")
        self.assertIn("did not click", out)
        self.assertEqual(self.fake.events[-1][:4], ("draw", 650, 400, "Step 1: Click Open"))
        self.assertNotIn("Click", self.tools())

    def test_turning_show_me_off_acts_again(self):
        self.look()
        pc.pc_show_me_how(True)
        pc.pc_show_me_how(False)
        pc.pc_click(650, 400)
        self.assertIn("Click", self.tools())

    def test_tools_are_registered_for_the_brain_and_count_as_pc_tools(self):
        from jarvis import live
        names = [f.__name__ for f in pc.PC_TOOLS]
        self.assertIn("pc_point", names)
        self.assertIn("pc_show_me_how", names)
        self.assertTrue(live.is_pc_tool("pc_point"))

    def test_the_window_is_click_through_and_hidden_from_captures(self):
        """The real window code asks Windows for these flags (checked as numbers: no desktop is needed)."""
        self.assertEqual(overlay.EX_TRANSPARENT, 0x20)  # clicks pass through
        self.assertEqual(overlay.EX_NOACTIVATE, 0x08000000)  # never takes focus
        self.assertEqual(overlay.WDA_EXCLUDEFROMCAPTURE, 0x11)  # not in screenshots

    def test_real_backend_is_not_started_off_windows(self):
        overlay.close()
        with mock.patch.object(overlay.sys, "platform", "linux"):
            self.assertIsNone(overlay._get())


if __name__ == "__main__":
    unittest.main()
