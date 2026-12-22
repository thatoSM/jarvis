"""Every tool answers with a status, one checkpoint guards what is said, and no request ends in silence."""
import ast
import copy
import inspect
import json
import pathlib
import pickle
import unittest

import test_commands  # noqa: F401  (installs the offline fakes)
import test_live

from jarvis import checkpoint, config, confirm, live, request, winsearch
from jarvis import result as res
from jarvis.request import Request
from jarvis.tools import ALL_TOOLS

m, c = test_live.msg, test_live.content


def _words_only(value) -> bool:
    """A return value that is certainly a plain string."""
    if isinstance(value, ast.JoinedStr):
        return True
    if isinstance(value, ast.Constant):
        return isinstance(value.value, str)
    if isinstance(value, ast.BinOp):
        return _words_only(value.left) or _words_only(value.right)
    if isinstance(value, ast.IfExp):
        return _words_only(value.body) or _words_only(value.orelse)
    if isinstance(value, ast.BoolOp):
        return any(_words_only(v) for v in value.values)
    return False


class EveryToolHasAStatus(unittest.TestCase):
    def test_no_tool_returns_bare_words(self):
        pc = pathlib.Path(__file__).parent.parent / "jarvis"
        functions = {f.__name__ for f in ALL_TOOLS} | {"pc_look", "pc_click", "pc_type", "pc_type_window", "pc_press", "pc_tabs", "pc_close_tab", "pc_steps", "pc_wait_for"}
        helpers = {"_call", "_read_screen", "_finish", "_do_click", "_do_type", "_do_press", "_do_scroll", "_do_wait_for", "_type_in_notepad",
                   "_type_refusal", "_by_search", "type_only", "run", "read_screen", "close", "_format", "_fallback", "permission", "refusal"}
        wrong = []
        for path in [*(pc / "tools").glob("*.py"), pc / "winsearch.py", pc / "screenread.py", pc / "confirm.py", pc / "stopflag.py"]:
            for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
                if not isinstance(node, ast.FunctionDef) or node.name not in functions | helpers:
                    continue
                if path.name == "screenread.py" and node.name != "read_screen":
                    continue
                wrong += [f"{path.name}:{r.lineno} {node.name}" for r in ast.walk(node) if isinstance(r, ast.Return) and r.value and _words_only(r.value)]
        self.assertEqual(wrong, [])

    def test_the_status_decides_not_the_wording(self):
        self.assertFalse(request.failed(res.ok("Nothing failed: could not be better.", "x")))
        self.assertTrue(request.failed(res.failed("All done.", "why")))
        self.assertTrue(request.failed("Opened chrome."))  # a tool that gave no status has confirmed nothing

    def test_a_copy_keeps_the_status(self):
        original = res.failed("No.", "why", say="Not done.")
        for made in (copy.deepcopy({"result": original})["result"], pickle.loads(pickle.dumps(original))):
            self.assertEqual((made, made.status, made.reason, made.say), ("No.", res.FAILED, "why", "Not done."))
        self.assertEqual(json.dumps({"result": original}), '{"result": "No."}')

    def test_a_refusal_and_a_no_are_refused(self):
        confirm.begin_turn("delete it")
        before = confirm._confirmer
        try:
            confirm.set_confirmer(lambda q: False)
            answer = confirm.permission("Delete it?")
        finally:
            confirm.set_confirmer(before)
        self.assertEqual((answer.status, answer.reason), (res.REFUSED, "user_no"))

    def test_windows_search_says_how_it_went(self):
        old = winsearch.bring_up
        winsearch.bring_up = lambda sleep=None: False
        try:
            self.assertEqual(winsearch.type_only("x").status, res.FAILED)
        finally:
            winsearch.bring_up = old


class TheCheckpoint(unittest.TestCase):
    def request(self, name, result, words="do it"):
        req = Request(words)
        req.record(name, {}, result)
        return req

    def test_a_claim_after_a_failure_becomes_the_truth_once(self):
        req = self.request("set_timer", res.failed("Timers can be at most 24 hours.", "too_long"))
        first = checkpoint.sentence(req, "Your timer is set.")
        second = checkpoint.sentence(req, "It is running now.")
        self.assertEqual(first, "Timers can be at most 24 hours.")
        self.assertNotIn("Timers can be", second)

    def test_an_unconfirmed_action_is_not_done(self):
        req = self.request("open_app", res.unconfirmed("I started it.", "no_window", say="I could not confirm that it opened."))
        self.assertEqual(checkpoint.answer(req, "Done."), "I could not confirm that it opened.")

    def test_positions_plans_and_repeats_are_not_said(self):
        req = self.request("pc_click", res.ok("Clicked.", "the screen changed"))
        self.assertEqual(checkpoint.answer(req, "I clicked Open at coordinates 106, 254. I clicked Open."), "I clicked Open.")
        self.assertEqual(checkpoint.answer(req, "The file is open now. The file is open now."), "The file is open now.")

    def test_the_clock_and_the_calculator_must_match(self):
        req = self.request("get_time", res.ok("Tuesday 22 December 2026, 17:13", "the PC clock"), "what time is it")
        self.assertEqual(checkpoint.answer(req, "It is about five."), "The time is 17:13.")
        req = self.request("pc_type_window", res.ok("Calculator shows 42 after typing 6*7=.", "the display"))
        req.figures = ([42.0], [42.0, 6.0, 7.0], "The Calculator shows 42.")
        self.assertEqual(checkpoint.answer(req, "Six times seven is 48."), "The Calculator shows 42.")
        self.assertEqual(checkpoint.answer(req, "Six times seven is 42."), "Six times seven is 42.")

    def test_an_answer_is_never_empty(self):
        self.assertEqual(checkpoint.answer(Request("hi"), "(no reply)"), checkpoint.NO_ANSWER)
        req = self.request("open_app", res.ok("Opened chrome.", "a window"))
        self.assertEqual(checkpoint.answer(req, ""), "Opened chrome.")

    def test_a_local_command_never_speaks_words_meant_for_the_model(self):
        said = checkpoint.local(res.asked("Nothing was opened. Ask the user exactly this: Chrome or Chromecast?", say="Chrome or Chromecast?"))
        self.assertEqual(said, "Chrome or Chromecast?")
        self.assertEqual(checkpoint.local(res.refused("The user said no. Do not try again.", "user_no", "You said no, so I changed nothing.")),
                         "You said no, so I changed nothing.")

    def test_how_a_request_ended(self):
        done = self.request("open_app", res.ok("Opened chrome.", "a window"))
        self.assertEqual(checkpoint.ending(done, "Chrome is open."), "done")
        self.assertEqual(checkpoint.ending(Request("hi"), "Hello."), "answered")
        self.assertEqual(checkpoint.ending(Request("hi"), ""), "failed")
        self.assertEqual(checkpoint.ending(self.request("open_app", res.asked("Which?")), "Which?"), "asked")
        self.assertEqual(checkpoint.ending(self.request("open_app", res.failed("No.", "x")), "No."), "failed")


class TypedAndOfflineToolsAreRecorded(unittest.TestCase):
    def test_a_recorded_tool_keeps_its_signature_and_result(self):
        def open_app(app_name: str) -> str:
            """Open."""
            return res.failed("There is no such app.", "not_found")
        confirm.begin_turn("open zed")
        wrapped = request.recorded(open_app)
        self.assertEqual(str(inspect.signature(wrapped)), str(inspect.signature(open_app)))
        wrapped(app_name="zed")
        self.assertEqual(confirm.current().problem(), "There is no such app.")
        confirm.end_turn()


class LiveIsNeverSilent(unittest.TestCase):
    def test_a_finished_turn_with_nothing_in_it_is_answered(self):
        session = test_live.FakeSession([[m(server_content=c(input_transcription=test_live.said("what is the capital of Lesotho"))),
                                          m(server_content=c(turn_complete=True))]])
        texts, send = [], session.send_realtime_input

        async def keep(**kw):
            if "text" in kw:
                texts.append(kw["text"])
            await send(**kw)
        session.send_realtime_input = keep
        s, _ = test_live.make(session, tools=[])
        spoken = []
        s._player_factory, s.say_local, s.no_answer_seconds = test_live.FakePlayer, spoken.append, 0.1
        before = config.FOLLOWUP_SECONDS, config.GEMINI_API_KEY, live.RELAY_WAIT
        config.FOLLOWUP_SECONDS, config.GEMINI_API_KEY, live.RELAY_WAIT = 0.2, "fake", 0.1
        try:
            s.converse(None, say=lambda line: None)
        finally:
            config.FOLLOWUP_SECONDS, config.GEMINI_API_KEY, live.RELAY_WAIT = before
        self.assertIn(checkpoint.NO_ANSWER, " ".join(texts + spoken))


if __name__ == "__main__":
    unittest.main()
