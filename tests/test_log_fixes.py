"""Fixes from Thato's PC log: screen questions never start the helper, helper starts without a console, own windows never captured,
slow tools are announced and given up, thinking is high only when needed."""
import asyncio
import os
import sys
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_commands  # noqa: E402,F401
from jarvis import config, intent, live, pcmcp, screenread  # noqa: E402
from jarvis.tools import pc  # noqa: E402


class ScreenQuestions(unittest.TestCase):
    def test_phrases(self):
        for t in ("Answer the question that's on the screen", "what does this say", "solve this", "read my screen", "what's on the screen"):
            self.assertTrue(screenread.is_screen_question(t), t)
        for t in ("open youtube", "what time is it", "click the send button"):
            self.assertFalse(screenread.is_screen_question(t), t)

    def test_pc_look_becomes_a_read_and_never_starts_the_helper(self):
        intent.set_user_text("Answer the question that's on the screen")
        try:
            with mock.patch.object(pc, "pc_read_screen", return_value="ANSWER") as rs, mock.patch.object(pc, "_read_screen") as helper:
                self.assertEqual(pc.pc_look(), "ANSWER")
            rs.assert_called_once()
            helper.assert_not_called()
        finally:
            intent.set_user_text(None)


class Thinking(unittest.TestCase):
    def test_easy_low_hard_high_reread_high(self):
        self.assertEqual(screenread.level_for("what does this say"), "low")
        self.assertEqual(screenread.level_for("find the domain of g(x)"), "high")
        self.assertEqual(screenread.level_for("what does this say", reread=True), "high")


class OwnWindows(unittest.TestCase):
    def test_skips_own_and_untitled_windows(self):
        wins = [(1, 100, "Jarvis subtitles", True), (2, 200, "", True), (3, 300, "Quiz - Chrome", True), (4, 400, "Notepad", True)]
        self.assertEqual(screenread.pick_window(wins, our_pid=100), 3)
        self.assertEqual(screenread.pick_window([(1, 100, "x", True), (2, 5, "windows-mcp", True)], 100), None)
        self.assertEqual(screenread.pick_window([(1, 7, "Helper", True), (2, 8, "Maths", True)], 100, own_pids={7}), 2)


class HelperStart(unittest.TestCase):
    def test_helper_python_is_used_when_found_else_uv(self):
        pcmcp._PY.clear()
        ok = lambda cmd: NS(returncode=0, stdout="warm\nC:\\u\\tools\\windows-mcp\\Scripts\\python.exe\n")  # noqa: E731
        with mock.patch.object(pcmcp.os.path, "isabs", return_value=True), mock.patch.object(pcmcp, "uv_command", return_value=["uv.exe"]):
            self.assertEqual(pcmcp.helper_python(ok), "C:\\u\\tools\\windows-mcp\\Scripts\\python.exe")
        pcmcp._PY.clear()
        bad = lambda cmd: NS(returncode=1, stdout="", stderr="")  # noqa: E731
        with mock.patch.object(pcmcp, "uv_command", return_value=["uv.exe"]):
            self.assertIsNone(pcmcp.helper_python(bad))
        pcmcp._PY.clear()


class SlowTool(unittest.TestCase):
    def test_gives_up_after_the_limit_and_says_still_working_once(self):
        s = live.LiveSession()
        spoken, cues = [], []
        s.local_speak = spoken.append
        s.soft_cue = lambda: cues.append(1)  # one voice: a soft tick, never a second voice saying a sentence
        s._run_tool = lambda name, args, heard: time.sleep(1.5) or "late"
        with mock.patch.object(config, "TOOL_STILL_WORKING", 0.2), mock.patch.object(config, "TOOL_GIVE_UP", 0.6):
            out = asyncio.run(s._run_one(NS(name="pc_look", args={}), "x"))
        self.assertIn("did not finish", out)
        self.assertEqual(spoken, [])
        self.assertEqual(cues, [1])


if __name__ == "__main__":
    unittest.main()
