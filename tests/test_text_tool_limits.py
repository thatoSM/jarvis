"""The Whisper/text path gives a tool the same time Live does: "still working" once, a limit per tool, longer for browser jobs."""
import time
import unittest
from unittest import mock

from jarvis import config, confirm, main, pagetext, request


class Limits(unittest.TestCase):
    def setUp(self):
        pagetext.forget()  # a page read by an earlier test in the same Python would refuse the tool at once

    def reply(self, ask):
        cues = []
        brain = mock.Mock(active="gemini", timings={})
        brain.ask.side_effect = lambda text, on_sentence=None: ask()
        with mock.patch.object(config, "TOOL_STILL_WORKING", 0.1), mock.patch.object(config, "TOOL_GIVE_UP", 0.4), \
                mock.patch.object(main, "_still_working", lambda s: cues.append(1)):
            return main.reply(brain, "tell me something long"), cues

    def tool(self, seconds, limit=None):
        def slow_tool():
            time.sleep(seconds)
            return "ok"
        if limit:
            slow_tool.give_up_seconds = limit
        return request.recorded(slow_tool)

    def ask_with(self, *tools):
        def ask():
            confirm.begin_turn("tell me something long")
            for t in tools:
                t()
            return "Here it is."
        return ask

    def test_each_tool_gets_its_own_time_and_one_cue(self):
        answer, cues = self.reply(self.ask_with(self.tool(0.25), self.tool(0.25), self.tool(0.25)))
        self.assertEqual(answer, "Here it is.")
        self.assertEqual(cues, [1])

    def test_a_long_tool_keeps_its_own_limit(self):
        answer, _cues = self.reply(self.ask_with(self.tool(0.8, limit=5.0)))
        self.assertEqual(answer, "Here it is.")

    def test_a_stuck_tool_is_given_up(self):
        answer, cues = self.reply(self.ask_with(self.tool(1.5)))
        self.assertIsNone(answer)
        self.assertEqual(cues, [1])


if __name__ == "__main__":
    unittest.main()
