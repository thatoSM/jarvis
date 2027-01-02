"""Five faults from your session of 2 January, 15:47 to 15:54."""
import asyncio
import unittest
from unittest import mock

import conversation as conv  # noqa: F401  (fake SDK and sound library first)
from jarvis import appwindow, config, features, live
from jarvis import request, result as res
from tests import replay


class TheSameCloseTwice(unittest.TestCase):
    def test_the_first_result_stands(self):
        req = request.Request("close claude")
        args = {"action": "close_program", "target": "claude"}
        self.assertIsNone(req.gave_up("system_action", args))
        req.record("system_action", args, res.ok("Closed claude.", "window gone"))
        self.assertIn("Not run again", req.gave_up("system_action", {**args, "target": "claude.exe"}))
        req.record("system_action", args, res.failed("claude has no window.", "no_window", say="I did not do that."))
        self.assertEqual((req.problem(), req.outcome()), ("", "Closed claude."))


class AnotherAlphabet(unittest.TestCase):
    def test_this_pcs_words_are_used(self):
        r = replay.Replay(self)
        r.hears("\u30af\u30ed\u30fc\u30c9\u3092\u9589\u3058\u3066", whisper="Close Claude.")
        self.assertEqual(r.c.user_text.strip(), "Close Claude.")

    def test_english_is_left_alone(self):
        self.assertFalse(live._foreign("Close Claude, ja, caf\u00e9 22."))

    def test_he_is_told_to_answer_in_english(self):
        self.assertIn("always answer in English", config.system_prompt())


class HisOwnApp(unittest.TestCase):
    def test_he_knows_what_down_and_up_are_and_looks_first(self):
        self.assertIn("download and upload speed", features.prompt())
        self.assertIn("pc_read_screen first", features.prompt())

    def test_a_slow_line_does_not_read_nothing(self):
        page = (appwindow.PAGE / "hud.js").read_text(encoding="utf-8")
        self.assertIn("kB/s", page)
        self.assertIn("Internet: down", (appwindow.PAGE / "index.html").read_text(encoding="utf-8"))

    def test_the_globe_opens_your_page(self):
        with mock.patch.object(appwindow.webbrowser, "open") as opened:
            appwindow.Api.open_hololab(None)
        opened.assert_called_once_with(appwindow.HOLOLAB)


if __name__ == "__main__":
    unittest.main()
