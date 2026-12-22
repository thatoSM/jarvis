"""realtest, offline: the scoring, and the harness driving the real Live code against a fake Google with delays, split tool
calls, early turn ends and a dropped line. Real speech, real Google and real apps only run on a PC (run.ps1 -Mode realtest)."""
import asyncio
import os
import tempfile
import types as pytypes
import unittest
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

    def cleanup(self):
        pass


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
        self.assertIn("**FAIL**", score.report([run1]))
        self.assertIn("**FAIL**", score.report([run1, [good] * 37 + [bad] * 3]))
        self.assertIn("**FAIL**", score.report([run1, [good] * 39 + [self.judge(False, ["Opened it."])]]))

    def test_there_are_40_requests_and_the_logged_sentences_are_in(self):
        said_ = " ".join(c.say for c in cases.CASES if c.log)
        self.assertEqual(len(cases.CASES), 40)
        for phrase in ("League of Legends", "Speedtest, GitHub, Google, and YouTube", "Solve", "calculator", "search bar"):
            self.assertIn(phrase, said_)


if __name__ == "__main__":
    unittest.main()
