"""Five ways to ask each kind of thing, with a scripted model. The model's tool call is written here; the guards that read your
words, the tool statuses, the checkpoint and the trace are the real code."""
import json
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import brain, checkpoint, config, confirm, localcmd, request, screenread, trace
from jarvis import result as res
from jarvis.tools import apps, pc, tabs, time_tool


class Scripted:
    """The model: calls the tool it was told to, then says its line."""
    name = "gemini"

    def __init__(self, calls, says):
        self.calls, self.says, self.results = calls, says, []

    def load_history(self):
        pass

    def ask(self, text, on_sentence=None, timings=None):
        self.results = [request.recorded(fn)(**args) for fn, args in self.calls]
        return self.says


def ask(words, calls, says):
    br = brain.Brain.__new__(brain.Brain)
    model = Scripted(calls, says)
    br.backends, br.active, br.clock, br._down, br.notice = [model], "gemini", lambda: 0.0, {}, lambda *a: None
    said = br.ask(words)
    return said, model.results, trace.line(confirm.current(), words, said, "text")


def pc_type_window(window: str, text: str) -> str:
    keys = pc.calculator_keys(text) if window == "Calculator" else None
    if keys:
        shown = str(int(eval(keys.rstrip("="), {"__builtins__": {}})))  # only digits and operators (calculator_keys checked)
        req = confirm.current()
        req.figures = ([float(shown)], [float(n) for n in pc.figures.numbers(keys)] + [float(shown)], f"The Calculator shows {shown}.")
        return res.ok(f"Calculator shows {shown} after typing {keys}.", "read from the display")
    return res.ok(f"Typed it into {window}: the box shows it.", "read back from the box")


def pc_read_screen(question: str = "") -> str:
    return res.ok("Question as read: x\nAnswer: Paris", "the reader's own check", say="The answer is Paris.")


APPS = ["Open Notepad.", "Can you open Notepad please?", "Start Notepad for me.", "Launch the Notepad app.", "Please fire up Notepad."]
TABS = ["Close the GitHub tab.", "Please close my GitHub tab.", "Can you close the tab for GitHub?", "Close GitHub's tab now.", "Close the tab called GitHub."]
TYPING = ["Type weather in the Windows search bar.", "Write weather in the search box.", "Put weather into the taskbar search.",
          "Type weather in the search field.", "Can you type weather in Windows search?"]
SUMS = [("Use the calculator to work out six times seven.", "6*7", 42), ("What is 12 plus 30 on the calculator?", "12+30", 42),
        ("Calculator: nine times nine.", "9*9", 81), ("Type 100 minus 1 in the calculator.", "100-1", 99), ("Add 5 and 6 in Calculator.", "5+6", 11)]
TIME = ["What time is it?", "Tell me the time.", "Have you got the time?", "What's the time now?", "Could you check the time for me?"]
SCREEN = ["What's on my screen?", "What does this say?", "Read the screen to me.", "Solve this.", "Answer the question on my screen."]


class FiveWordings(unittest.TestCase):
    def setUp(self):
        self.addCleanup(confirm.set_confirmer, confirm._confirmer)
        confirm.set_confirmer(lambda question: False)

    def check(self, said, results, line, expect_said, ending):
        self.assertEqual(said, expect_said)
        self.assertTrue(results and all(r.status == res.OK for r in results), [(r, r.status) for r in results])
        self.assertEqual(line["ending"], ending)
        self.assertEqual([t["status"] for t in line["tools"]], ["ok"] * len(results))
        self.assertTrue(all(t["checked"] for t in line["tools"]), line)

    def test_apps(self):
        with mock.patch.object(apps.subprocess, "Popen") as started, mock.patch.object(apps, "_needs_question", lambda name: False), \
                mock.patch.object(apps, "_can_verify", False), mock.patch.object(apps.overlay, "show_me_on", lambda: False):
            for words in APPS:
                with self.subTest(words):
                    started.reset_mock()
                    self.check(*ask(words, [(apps.open_app, {"app_name": "notepad"})], "Notepad is open."), "Notepad is open.", "done")
                    self.assertEqual(started.call_count, 1)

    def test_tabs(self):
        for words in TABS:
            with self.subTest(words), mock.patch.object(tabs, "read_tabs", lambda: ["Inbox", "GitHub"]), \
                    mock.patch.object(tabs, "switch_to", lambda name: True), \
                    mock.patch.object(tabs.pc, "_call", lambda *a, **k: res.ok("Pressed.", "sent")), \
                    mock.patch.object(tabs.pc, "wait_for_change", lambda *a, **k: None), mock.patch.object(tabs, "_in_front", lambda name: False), \
                    mock.patch.object(apps.webbrowser, "open") as opened:
                said, results, line = ask(words, [(tabs.pc_tabs, {"action": "close", "names": ["GitHub"]})], "I closed the GitHub tab.")
                self.check(said, results, line, "I closed the GitHub tab.", "done")
                # asked to close: nothing new may be opened in the same breath
                self.assertEqual(ask(words, [(apps.open_website, {"url": "https://github.com"})], "Done.")[1][0].status, res.REFUSED)
                opened.assert_not_called()

    def test_typing(self):
        for words in TYPING:
            with self.subTest(words):
                self.check(*ask(words, [(pc_type_window, {"window": "Search", "text": "weather"})], "I typed weather."), "I typed weather.", "done")
                from jarvis import intent
                intent.set_user_text(words)
                self.addCleanup(intent.set_user_text, None)
                self.assertTrue(intent.search_type_only(), "Enter would be allowed for a type-only request")

    def test_sums(self):
        for words, keys, value in SUMS:
            with self.subTest(words):
                calls = [(pc_type_window, {"window": "Calculator", "text": keys})]
                self.check(*ask(words, calls, f"It is {value}."), f"It is {value}.", "done")
                self.assertEqual(ask(words, calls, f"It is {value + 1}.")[0], f"The Calculator shows {value}.")

    def test_time(self):
        import datetime

        class Clock(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 22, 17, 13)
        with mock.patch.object(time_tool, "datetime", Clock):
            for words in TIME:
                with self.subTest(words):
                    calls = [(time_tool.get_time, {})]
                    self.check(*ask(words, calls, "It is 17:13."), "It is 17:13.", "answered")
                    self.assertEqual(ask(words, calls, "It's about five.")[0], "The time is 17:13.")

    def test_screen(self):
        for words in SCREEN:
            with self.subTest(words):
                self.assertTrue(screenread.is_screen_question(words))
                self.check(*ask(words, [(pc_read_screen, {"question": words})], "It says Paris."), "It says Paris.", "answered")

    def test_local_commands_answer_too(self):
        for words in ("What time is it?", "What's the time", "Tell me the time", "Jarvis, time please", "What is the time now"):
            with self.subTest(words), mock.patch.object(localcmd, "ENABLED", True):
                self.assertRegex(checkpoint.local(localcmd.try_local(words)), r"\d\d:\d\d")


class TheTrace(unittest.TestCase):
    def test_one_line_per_request_on_disk_and_never_in_your_folder(self):
        self.assertNotEqual(config.DATA_DIR, config.ROOT / "data")
        for path in (config.TRACE_FILE, config.GEMINI_FAIL_LOG, config.PC_STEP_LOG, config.ACTION_LOG_FILE, config.MISTAKE_LOG_FILE):
            self.assertNotIn(config.ROOT / "data", path.parents, path)
        before = config.TRACE_FILE.read_text().count("\n") if config.TRACE_FILE.exists() else 0
        req = request.Request("open zed")
        req.record("open_app", {}, res.failed("There is no app called zed.", "not_found", "the installed apps"))
        req.spoken.append("There is no app called zed.")
        trace.finish(req, "live")
        trace.finish(req, "live")
        lines = config.TRACE_FILE.read_text().splitlines()
        self.assertEqual(len(lines), before + 1)
        self.assertEqual(json.loads(lines[-1]) | {"time": ""}, {
            "time": "", "path": "live", "heard": "open zed", "ending": "failed", "said": "There is no app called zed.",
            "tools": [{"tool": "open_app", "status": "failed", "reason": "not_found", "checked": "the installed apps"}]})


if __name__ == "__main__":
    unittest.main()
