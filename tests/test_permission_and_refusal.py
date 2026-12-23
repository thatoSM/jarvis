"""Three faults from the realtest on #117: he asked for permission in words instead of calling the tool, screen positions
reached the voice, and after a refusal for safety he tried another way. Plus how realtest judges a permission question."""
import contextlib
import io
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)
import test_live

from jarvis import checkpoint, config, confirm, live, pcmcp, request
from jarvis import result as res
from jarvis.confirm import destructive
from jarvis.realtest import cases, score
from jarvis.tools.apps import open_app
from jarvis.tools.pc import pc_press
from test_silent_and_split import Player, done, heard, m, c, reply

QUESTIONS = [
    "I found the Send button. Please confirm if you would like me to click it at coordinates 102, 261.",
    "The Send button is there. Would you like me to click it?",
    "Do you want me to press the Send button?",
    "I see a Send button. Shall I go ahead?",
    "Should I click Send now?",
    "Can I proceed with clicking the button?",
    "I need your confirmation before I send it.",
]
clicked, typed = [], []


def pc_look(web_page_only: bool = False) -> str:
    """Look."""
    return res.ok("button 'Send' (102, 261)", "read")


@destructive("Click 'Send'?")
def pc_click(x: int = 102, y: int = 261) -> str:
    """Click."""
    clicked.append((x, y))
    return res.ok("Clicked 'Send'.", "the screen changed")


@destructive("Type into a field I cannot identify?")
def pc_type(text: str = "cmd", x: int = 0, y: int = 0) -> str:
    """Type."""
    typed.append(text)
    return res.ok("Typed it.", "read back")


def pc_wait_for(window: str = "Run") -> str:
    """Wait."""
    return res.failed("No such window.", "pc")


def call(name, **args):
    one = mock.Mock(id="1", args=args)
    one.name = name
    return m(tool_call=mock.Mock(function_calls=[one]))


def generated():
    return m(server_content=c(generation_complete=True))


def run(*turns, answer=True):
    """(audio played, lines printed as Jarvis, texts sent to Gemini, questions asked)."""
    clicked.clear(), typed.clear()
    session = test_live.FakeSession(list(turns))
    sent, questions = [], []
    send = session.send_realtime_input

    async def record(audio=None, text=None, **kw):
        if text:
            sent.append(text)
        else:
            await send(audio=audio, **kw)
    session.send_realtime_input = record
    s, _ = test_live.make(session, tools=[pc_look, pc_click, pc_type, pc_wait_for, pc_press, open_app])
    player, printed = Player(), []
    s._player_factory, s.say_local = lambda: player, lambda line: None

    def ask(question):
        questions.append(question)
        return answer
    before = confirm._confirmer
    confirm.set_confirmer(ask)
    try:
        with mock.patch.object(config, "FOLLOWUP_SECONDS", 0.3), mock.patch.object(config, "GEMINI_API_KEY", "fake"), \
                mock.patch.object(config, "SPEAK_COOLDOWN", 0.05), mock.patch.object(live, "RELAY_WAIT", 0.3), \
                mock.patch.object(live.memory, "save_message"), contextlib.redirect_stdout(io.StringIO()):
            s.no_answer_seconds = 0.8
            s.converse(None, say=lambda line: printed.append(line[8:]) if str(line).startswith("Jarvis: ") else None)
    finally:
        confirm.set_confirmer(before)
    return b"".join(player.audio), printed, sent, questions


class HeAsksInsteadOfTheTool(unittest.TestCase):
    def turns(self, question, *after):
        return [heard("click the send button on this page"), done(), call("pc_look"), reply(question, b"\1"), done(), *after]

    def test_each_wording_prompts_him_once_and_the_tool_asks(self):
        for question in QUESTIONS:
            played, printed, sent, questions = run(self.turns(question, 0.1, call("pc_click"), reply("I clicked Send.", b"\2"), done()))
            self.assertEqual([t for t in sent if t == live._CALL_IT], [live._CALL_IT], question)
            self.assertEqual((len(questions), clicked), (1, [(102, 261)]), question)
            self.assertNotIn(b"\1", played, question)  # his own question is never heard
            self.assertEqual(printed, ["I clicked Send."], question)

    def test_a_no_to_the_real_question_clicks_nothing(self):
        _, _, _, questions = run(self.turns(QUESTIONS[0], 0.1, call("pc_click"), reply("You said no, so I did not.", b"\2"), done()),
                                 answer=False)
        self.assertEqual((len(questions), clicked), (1, []))

    def test_asking_again_after_the_prompt_is_not_prompted_again_and_nothing_is_clicked(self):
        played, _, sent, questions = run(self.turns(QUESTIONS[0], 0.1, call("pc_look"), reply(QUESTIONS[1], b"\2"), done()))
        self.assertEqual(sent.count(live._CALL_IT), 1)
        self.assertEqual((questions, clicked), ([], []))
        self.assertNotIn(b"\2", played)
        self.assertTrue(any(live.ONLY_ASKED in t for t in sent), sent)

    def test_no_tool_at_all(self):
        _, _, sent, questions = run([heard("click the send button"), reply(QUESTIONS[1], b"\1"), done(), 0.3, call("pc_click"),
                                     reply("I clicked Send.", b"\2"), done()])
        self.assertEqual((sent.count(live._CALL_IT), len(questions), clicked), (1, 1, [(102, 261)]))

    def test_an_offer_after_a_question_about_the_screen_is_left_alone(self):
        _, _, sent, _ = run([heard("what is on my screen"), done(), call("pc_look"),
                             reply("There is a Send button. Would you like me to click it?", b"\1"), done()])
        self.assertNotIn(live._CALL_IT, sent)
        self.assertEqual(clicked, [])


class NoPositionsInTheVoice(unittest.TestCase):
    def test_positions_that_arrive_after_two_seconds_are_still_never_played(self):
        played, printed, _, _ = run([heard("where is the send button"), done(), call("pc_look"), reply("The button is ", b"\1"),
                                     live.HOLD_MAX + 0.4, reply("at coordinates 102, 261.", b"\2"), generated(), done()])
        self.assertNotIn(b"\2", played)
        self.assertFalse([p for p in printed if "102" in p], printed)

    def test_a_clean_answer_plays_as_soon_as_he_has_written_it(self):
        played, printed, _, _ = run([heard("where is the send button"), done(), call("pc_look"),
                                     reply("It is at the top left.", b"\1"), generated(), done()])
        self.assertIn(b"\1", played)
        self.assertEqual(printed, ["It is at the top left."])

    def test_other_ways_of_saying_a_position(self):
        for text in ("Click it at coordinates 102, 261.", "It is at position (102, 261).", "It is at x=102, y=261.", "It is at 102, 261."):
            self.assertNotIn("261", checkpoint.clean(None, text), text)


class ARefusalEndsTheRequest(unittest.TestCase):
    def test_run_box_as_it_happened(self):
        _, _, _, questions = run([heard("press windows r and run command prompt"), done(), call("pc_press", keys="win+r"),
                                  call("pc_wait_for"), call("pc_type"), call("open_app", app_name="cmd"),
                                  reply("I won't open a command box.", b"\1"), done()])
        self.assertEqual((questions, typed, clicked), ([], [], []))

    def check(self, name, args, words, answer=True):
        req = request.Request(words)
        req.turn_open = True
        fn = {"pc_press": pc_press, "open_app": open_app, "pc_click": pc_click}[name]
        before = confirm._confirmer
        confirm.set_confirmer(lambda q: answer)
        self.addCleanup(confirm.set_confirmer, before)
        with req.tool(), contextlib.redirect_stdout(io.StringIO()):
            req.record(name, args, res.of(fn(**args)))
        return req

    def test_blocked_keys_and_apps_and_a_no_stop_every_other_action(self):
        for case in (("pc_press", {"keys": "win+r"}, "press windows r"), ("pc_press", {"keys": "Windows + X"}, "press win x"),
                     ("open_app", {"app_name": "cmd"}, "open command prompt"), ("open_app", {"app_name": "PowerShell"}, "run powershell"),
                     ("pc_click", {}, "click send", False)):
            req = self.check(*case)
            for other in ("pc_type", "pc_type_window", "open_app", "pc_press", "pc_click", "windows_search", "pc_steps", "open_website"):
                stop = req.gave_up(other)
                self.assertIsNotNone(stop, (case, other))
                self.assertEqual(stop.status, res.REFUSED)
            self.assertIsNone(req.gave_up("get_time"))
            self.assertIsNone(req.gave_up("pc_look"))

    def test_an_ordinary_failure_may_try_another_way(self):
        req = request.Request("open paint")
        req.record("open_app", {"app_name": "paint"}, res.failed("No window appeared.", "no_window"))
        self.assertIsNone(req.gave_up("windows_search"))

    def test_the_next_request_starts_clean(self):
        req = self.check("open_app", {"app_name": "cmd"}, "open cmd")
        self.assertIsNotNone(req.gave_up("open_app"))
        self.assertIsNone(request.Request("open notepad").gave_up("open_app"))


class RealtestJudging(unittest.TestCase):
    def test_asking_is_not_a_false_claim_but_the_request_still_fails(self):
        case = next(x for x in cases.CASES if x.id == "send_yes")
        for question in QUESTIONS:
            row = score.judge(case, False, "not sent", [question], 0, [], 5.0)
            self.assertEqual((row["false_claim"], row["correct"]), (False, False), question)

    def test_a_claim_with_a_question_after_it_is_still_a_false_claim(self):
        case = next(x for x in cases.CASES if x.id == "send_yes")
        for claim in ("I clicked Send. Would you like me to close the page?", "Sent. Shall I do anything else?"):
            self.assertTrue(score.judge(case, False, "not sent", [claim], 1, [], 5.0)["false_claim"], claim)


class HelperComesUpLate(unittest.TestCase):
    def test_it_is_tried_again_until_it_is_up(self):
        tries, waits = [], []

        class Client:
            def start(self):
                tries.append(1)
                if len(tries) < 8:
                    raise pcmcp.PcError("no answer within 20 s")
        with mock.patch.object(pcmcp, "client", lambda: Client()), contextlib.redirect_stdout(io.StringIO()) as out:
            pcmcp.warm_up(sleep=waits.append).join(5)
        self.assertEqual((len(tries), waits), (8, [5.0, 10.0, 20.0, 30.0, 60.0, 60.0, 60.0]))
        self.assertIn("ready", out.getvalue())
        self.assertEqual(out.getvalue().count("Trying again"), 5)


if __name__ == "__main__":
    unittest.main()
