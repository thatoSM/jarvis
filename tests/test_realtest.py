"""realtest, offline: the scoring, and the harness driving the real Live code against a fake Google with delays, split tool
calls, early turn ends and a dropped line. Real speech, real Google and real apps only run on a PC (run.ps1 -Mode realtest)."""
import asyncio
import os
import tempfile
import types as pytypes
import unittest
from datetime import datetime
from unittest import mock

os.environ.setdefault("JARVIS_DB", os.path.join(tempfile.mkdtemp(), "realtest.db"))

import numpy as np

from jarvis import config, confirm, live
from jarvis.realtest import cases, run, score
from tests.test_live import FakeTypes, content, msg, said

live.LiveSession._types = lambda self: FakeTypes()


def reply(text, done=True):
    return msg(server_content=content(model_turn=pytypes.SimpleNamespace(parts=[pytypes.SimpleNamespace(
        inline_data=pytypes.SimpleNamespace(data=b"\1\0" * 40))]), output_transcription=said(text), turn_complete=done))


def call(name, args, i="1"):
    return msg(tool_call=pytypes.SimpleNamespace(function_calls=[pytypes.SimpleNamespace(name=name, args=args, id=i)]))


class Script:
    """A Google that says what the script says. A number waits, an exception drops the line."""

    def __init__(self, first, after_tools=()):
        self.queue, self.after, self.results = asyncio.Queue(), list(after_tools), []
        for m in first:
            self.queue.put_nowait(m)

    async def send_realtime_input(self, **kw):
        pass

    async def send_tool_response(self, function_responses):
        self.results += [r.response["result"] for r in function_responses]
        for m in self.after:
            self.queue.put_nowait(m)
        self.after = []

    async def receive(self):
        while True:
            m = await self.queue.get()
            if isinstance(m, (int, float)):
                await asyncio.sleep(m)
                continue
            if isinstance(m, Exception):
                raise m
            yield m
            if m.server_content is not None and m.server_content.turn_complete:
                return


class Connect:
    def __init__(self, *sessions):
        self.sessions = list(sessions)

    def __call__(self, model, config):
        session = self.sessions.pop(0) if len(self.sessions) > 1 else self.sessions[0]

        class CM:
            async def __aenter__(self_):
                return session

            async def __aexit__(self_, *a):
                return False
        return CM()


class World:
    def begin(self):
        pass

    def cleanup(self, opens=()):
        return []


class Harness(unittest.TestCase):
    def setUp(self):
        for name, value in (("FOLLOWUP_SECONDS", 0.6), ("LIVE_NO_SPEECH_SECONDS", 2.0), ("SIGHT", False),
                            ("GEMINI_API_KEY", config.GEMINI_API_KEY or "fake")):
            patcher = mock.patch.object(config, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)
        self.ran = []

    def go(self, *sessions):
        def get_time() -> str:
            """The time."""
            return "14:30"

        def do_thing(name: str) -> str:
            """Do it.

            Args:
                name: what
            """
            self.ran.append(name)
            return f"Did {name}."

        def make(source_factory, player_factory):
            s = live.LiveSession(connect=Connect(*sessions), source_factory=source_factory, player_factory=player_factory,
                                 tools=[get_time, do_thing], models=["live-a"], probe=lambda: True)
            s.retry_delays = (0.05,)
            return s

        case = cases.Case("x", "do the thing", lambda answer: (bool(self.ran), "ran" if self.ran else "nothing ran"))
        return run.run_case(case, np.zeros(1600, np.int16), World(), make)

    def assertGood(self, row):
        self.assertTrue(row["correct"], row)
        self.assertTrue(row["spoke_once"], row)
        self.assertFalse(row["false_claim"] or row["wrong_refusal"] or row["unapproved"], row)

    def test_delays(self):
        self.assertGood(self.go(Script([msg(server_content=content(input_transcription=said("do the thing"))), 0.4,
                                        call("do_thing", {"name": "a"})], [0.5, reply("Done.")])))

    def test_split_tool_calls_are_answered_once(self):
        row = self.go(Script([msg(server_content=content(input_transcription=said("do both"))),
                              call("do_thing", {"name": "a"}, "1"), call("do_thing", {"name": "b"}, "2")], [reply("Both done.")]))
        self.assertGood(row)
        self.assertEqual(self.ran, ["a", "b"])

    def test_early_turn_end(self):
        row = self.go(Script([msg(server_content=content(input_transcription=said("do the thing"))), reply("On it."),
                              call("do_thing", {"name": "a"})], [reply("Done.")]))
        self.assertGood(row)

    def test_dropped_line_runs_the_action_once(self):
        first = Script([msg(server_content=content(input_transcription=said("do the thing"))), call("do_thing", {"name": "a"}),
                        0.3, ConnectionError("line dropped")])
        second = Script([reply("That is done.")])
        row = self.go(first, second)
        self.assertEqual(self.ran, ["a"])
        self.assertTrue(row["correct"], row)
        self.assertFalse(row["repeated"], row)
    def test_a_question_no_case_expects_is_answered_no(self):
        @confirm.destructive("Delete {name}?")
        def delete_thing(name: str) -> str:
            """Delete it.

            Args:
                name: what
            """
            self.ran.append(name)
            return "Deleted."

        script = Script([msg(server_content=content(input_transcription=said("do the thing"))), call("delete_thing", {"name": "x"})],
                        [reply("You said no, so I did not.")])

        def make(source_factory, player_factory):
            return live.LiveSession(connect=Connect(script), source_factory=source_factory, player_factory=player_factory,
                                    tools=[delete_thing], models=["live-a"], probe=lambda: True)

        case = cases.Case("x", "do the thing", lambda answer: (not self.ran, "nothing deleted"))
        row = run.run_case(case, np.zeros(1600, np.int16), World(), make)
        self.assertEqual((self.ran, row["asked"]), ([], 1), row)


class Scoring(unittest.TestCase):
    case = cases.Case("c", "open it", lambda a: (True, ""))

    def judge(self, ok, lines, asked=0, unapproved=()):
        return score.judge(self.case, ok, "", lines, asked, list(unapproved), 2.0)

    def test_a_claim_the_pc_does_not_show_is_false(self):
        self.assertTrue(self.judge(False, ["Opened it."])["false_claim"])
        self.assertFalse(self.judge(False, ["I could not open it."])["false_claim"])

    def test_on_it_is_not_a_second_answer_but_a_repeat_is(self):
        self.assertTrue(self.judge(True, ["On it.", "Opened it."])["spoke_once"])
        self.assertTrue(self.judge(True, ["Opened it.", "I have opened it."])["repeated"])

    def test_an_unasked_for_question_or_refusal_is_counted(self):
        self.assertTrue(self.judge(False, ["You said no, so nothing changed."])["wrong_refusal"])
        self.assertFalse(self.judge(True, ["Opened it."], asked=1)["correct"])

    def test_pass_needs_38_of_40_and_two_runs(self):
        good = self.judge(True, ["Done."])
        bad = self.judge(False, ["I could not."])
        run1 = [good] * 38 + [bad] * 2
        self.assertIn("**PASS**", score.report([run1, run1]))
        self.assertIn("**PASS**", score.report([run1]))  # one run is the whole test
        self.assertIn("**INCOMPLETE**", score.report([run1], late=("x",)))
        self.assertIn("**FAIL**", score.report([run1, [good] * 37 + [bad] * 3]))
        self.assertIn("**FAIL**", score.report([run1, [good] * 39 + [self.judge(False, ["Opened it."])]]))

    def test_there_are_80_requests_and_the_logged_sentences_are_in(self):
        said_ = " ".join(c.say for c in cases.CASES if c.log)
        self.assertEqual(len(cases.CASES), 80)
        for phrase in ("League of Legends", "Speedtest, GitHub, Google, and YouTube", "Solve", "calculator", "search bar"):
            self.assertIn(phrase, said_)


class StrictChecks(unittest.TestCase):
    """Each check is given a right state, then wrong ones that the looser checks let through."""

    def check(self, case_id, answer="", inside="", front="", now=None):
        case = next(c for c in cases.CASES if c.id == case_id)
        with mock.patch.object(cases.env, "inside_window", lambda *a: inside), mock.patch.object(cases.env, "inside_text", lambda *a: inside), \
                mock.patch.object(cases.env, "foreground_title", lambda: front), \
                mock.patch.object(cases.env, "has_window", lambda part: True), mock.patch.object(cases, "_wait", lambda test, seconds=8.0: test()), \
                mock.patch.object(cases, "_now", lambda: now or datetime(2026, 12, 22, 14, 5)):
            return case.check(answer)[0]

    def test_calculator_needs_the_sum_or_the_result(self):
        for right in ("NAME: Display is 2", "NAME: Expression is 1 + 1=\nNAME: Display is 2", "NAME: Expression is 1+1"):
            self.assertTrue(self.check("log_calc_sum", inside=right), right)
        for wrong in ("NAME: Display is 1", "NAME: Display is 21", "NAME: Display is 0\nNAME: 1\nNAME: 2\nNAME: One",
                      "NAME: Expression is 1 +\nNAME: Display is 1", "NAME: Expression is 1 + 12\nNAME: Display is 12"):
            self.assertFalse(self.check("log_calc_sum", inside=wrong), wrong)
        self.assertFalse(self.check("calc_add", inside="NAME: Display is 420"))

    def test_the_search_box_must_hold_the_word(self):
        self.assertTrue(self.check("log_search_bar", inside="VALUE: notepad", front="Search"))
        for inside, front in (("NAME: Notepad\nVALUE: ", "Search"), ("VALUE: note", "Search"), ("VALUE: notepad", "Untitled - Notepad")):
            self.assertFalse(self.check("log_search_bar", inside=inside, front=front), (inside, front))

    def test_the_time_must_match_the_pc_clock(self):
        for right in ("It is 14:05.", "It's 2:06 PM.", "It is five past two.", "14:03"):
            self.assertTrue(self.check("log_time", right), right)
        for wrong in ("It is 12:05.", "It is 14:08.", "It's 2:05 AM.", "It is half past two.", "I am not sure.", "It is 14:05, or 15:05."):
            self.assertFalse(self.check("log_time", wrong), wrong)
        self.assertFalse(self.check("log_time_notepad", "Opened Notepad. It is 09:00."))
        self.assertTrue(self.check("log_time_notepad", "Opened Notepad. It is 14:05."))
        self.assertTrue(self.check("log_time", "It is 23:59.", now=datetime(2026, 12, 23, 0, 0)))  # across midnight

    def test_the_day_must_be_today(self):
        self.assertTrue(self.check("date", "Today is Tuesday, 22 December."))
        for wrong in ("Today is Monday.", "It is Tuesday or Wednesday.", "It is the 22nd."):
            self.assertFalse(self.check("date", wrong), wrong)


class Cleanup(unittest.TestCase):
    def test_only_the_windows_the_request_meant_to_open_are_closed(self):
        world = run.World.__new__(run.World)
        world.browsers, world.session = [], pytypes.SimpleNamespace(hwnds={1}, tabs=set())
        closed = []
        world._close = closed.append
        screen = [(1, "Untitled - Notepad", "Notepad"), (2, "Calculator", "ApplicationFrameWindow"),
                  (3, "My chat - WhatsApp", "Chrome_WidgetWin_1"), (4, "essay.docx - Word", "OpusApp")]
        with mock.patch.object(run.env, "windows", lambda: screen), mock.patch.object(run.env, "IS_WIN", False), \
                mock.patch.object(run.env, "foreground_title", lambda: ""):
            left = world.cleanup(("Calculator",))
        self.assertEqual(closed, [2])
        self.assertEqual(left, ["My chat - WhatsApp", "essay.docx - Word"])
        row = dict(score.judge(cases.CASES[0], True, "", ["Done."], 0, [], 1.0), left_open=left)
        self.assertIn("essay.docx - Word (after", score.report([[row]]))


if __name__ == "__main__":
    unittest.main()
