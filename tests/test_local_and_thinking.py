"""PR 4: simple commands never reach the model; tools and thinking depend on the request; banking pages stop PC actions."""
import os
import sys
import unittest
from unittest import mock

os.environ.setdefault("GEMINI_API_KEY", "test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_commands  # noqa: F401,E402  (fake Gemini first)
from jarvis import localcmd, main, thinking  # noqa: E402
from jarvis.tools import ALL_TOOLS, apps, timers  # noqa: E402


class Local(unittest.TestCase):
    def setUp(self):
        # other tests (the human-like rig) switch these off / on globally: set what this class needs
        self._saved = (localcmd.ENABLED, apps._needs_question)
        localcmd.ENABLED, apps._needs_question = True, lambda name: False
        self.addCleanup(lambda: setattr(localcmd, "ENABLED", self._saved[0]))
        self.addCleanup(lambda: setattr(apps, "_needs_question", self._saved[1]))

    def test_commands_answered_without_the_model(self):
        with mock.patch.object(localcmd, "press_volume") as vol, mock.patch.object(localcmd, "scroll") as scr, \
                mock.patch.object(apps.subprocess, "Popen") as popen, mock.patch.object(apps.webbrowser, "open", return_value=True) as web:
            self.assertTrue(localcmd.try_local("Jarvis, what time is it?").startswith("It is "))
            self.assertIn("Timer", localcmd.try_local("set a timer for 5 minutes"))
            self.assertIn("Timer", localcmd.try_local("start a timer for ten seconds"))
            self.assertEqual(localcmd.try_local("volume up"), "Louder.")
            self.assertEqual(localcmd.try_local("turn the volume down"), "Quieter.")
            localcmd.try_local("mute")
            self.assertEqual(localcmd.try_local("set the volume to 40"), "Volume 40 percent.")
            self.assertEqual(localcmd.try_local("scroll down"), "Scrolled.")
            self.assertIn("Opened", localcmd.try_local("open notepad"))
            self.assertIn("Opened", localcmd.try_local("please open YouTube"))
            self.assertEqual(localcmd.try_local("stop"), "Okay, stopped.")
        self.assertEqual(vol.call_args_list[0].args, ("up", 5))
        scr.assert_called_with("down")
        popen.assert_called()
        self.assertEqual(web.call_args.args[0], "https://www.youtube.com")
        self.assertIn("Which timer", timers.cancel_timer())  # two timers: it asks (used to deadlock)
        for e in list(timers._timers.values()):
            e["timer"].cancel()
        timers._timers.clear()

    def test_anything_else_goes_to_the_model(self):
        for text in ("open the file called report and read it to me", "what is the weather like", "tell me about the volume of a sphere",
                     "scroll through my emails and tell me which ones are urgent", "set a timer for five minutes and then open youtube"):
            self.assertIsNone(localcmd.try_local(text), text)

    def test_reply_uses_it_and_never_calls_the_model(self):
        brain = mock.Mock()
        spoken = []
        speaker = mock.Mock(speak=spoken.append, speak_part=spoken.append, engine="x", cues=None, is_speaking=lambda: False, wait=lambda: None)
        with mock.patch.object(localcmd, "press_volume"):
            main.reply(brain, "volume up", speaker)
        brain.ask.assert_not_called()


class Thinking(unittest.TestCase):
    def test_levels(self):
        self.assertEqual(thinking.level_for("open notepad", failed=False), "minimal")
        self.assertEqual(thinking.level_for("what is two plus two", failed=False), "minimal")
        self.assertEqual(thinking.level_for("solve this equation", failed=False), "high")
        self.assertEqual(thinking.level_for("delete my note", failed=False), "high")
        self.assertEqual(thinking.level_for("hello", failed=True), "high")

    def test_failure_makes_only_the_next_request_think_harder(self):
        thinking.failed_recently = True
        self.assertEqual(thinking.level_for("hello"), "high")
        self.assertEqual(thinking.level_for("hello"), "minimal")

    def test_plain_questions_get_no_pc_tools(self):
        names = lambda text: {f.__name__ for f in thinking.select_tools(ALL_TOOLS, text)}  # noqa: E731
        self.assertFalse({n for n in names("what is the capital of France") if n.startswith("pc_")})
        self.assertIn("get_time", names("what is the capital of France"))
        if any(f.__name__.startswith("pc_") for f in ALL_TOOLS):
            self.assertIn("pc_click", names("click the send button on the screen"))


if __name__ == "__main__":
    unittest.main()
