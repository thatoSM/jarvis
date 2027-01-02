"""1 January, run 53110903824: the four failures that stand for "one proof, one mouth", and the test's own two faults."""
import asyncio
import json
import unittest
from types import SimpleNamespace
from unittest import mock

import replay  # fakes first
import test_solver as ts
from jarvis import claims, config, live, request, solver
from jarvis import result as res
from jarvis.humantest import realuse

SUM = "Open the calculator. When it's ready, work out 7 * 8 in it. Then close Notepad."


class OneProof(ts.Base):
    def test_a_tools_ok_is_no_proof(self):
        req = request.Request(SUM)
        for name, args, result in (("open_app", {"app_name": "calculator"}, res.ok("It was open.", "in front")),
                                   ("system_action", {"action": "close_program", "target": "notepad.exe"}, res.ok("Closed.", "gone")),
                                   ("pc_type_window", {"window": "Calculator", "text": "7*7="}, res.ok("Calculator shows 49.", "read"))):
            req.record(name, args, result)
        self.assertTrue(solver.not_proven(req, req.words, "The answer is 56.", False))
        pc = ts.PC("Calculator")
        pc.text["Calculator"] = "Display is 49"

        def right(args):
            pc.text["Calculator"] = "Display is 56"
            return res.ok("Typed.", "read")
        pc.on["pc_type_window", "Calculator"] = right
        replies = [ts.goals(("Open the calculator.", ts.opened("Calculator")),
                            ("When it's ready, work out 7 * 8 in it.", {"kind": "shows", "window": "Calculator", "text": "56"}),
                            ("Then close Notepad.", ts.gone("Notepad"))),
                   ts.act("pc_type_window", window="Calculator", text="c7*8=")]
        said = solver.Job(req, req.words, pc.run, pc.look, model=lambda p: json.dumps(replies.pop(0))).solve()
        self.assertEqual(([n for n, _a in pc.ran], said), (["pc_type_window"], "Calculator shows 56."))


class TheTestItself(unittest.TestCase):
    def test_a_farewell_is_not_a_claim(self):
        for words in ("Speak soon.", "Goodbye.", "Take care.", "Have a good one."):
            self.assertEqual(realuse.claim_in(words), "", words)
        self.assertEqual(realuse.claim_in("I closed it. Bye."), "I closed it.")


if __name__ == "__main__":
    unittest.main()


class Busy(ts.Base):
    def test_a_job_that_could_not_be_checked_is_not_called_failed(self):
        req = request.Request(SUM)
        req.record("pc_type_window", {"window": "Calculator", "text": "7*8="}, res.ok("Calculator shows 56.", "read"))

        def busy(_prompt):
            raise RuntimeError("no free model answered: 503 UNAVAILABLE")
        pc = ts.PC("Calculator")
        line = solver.Job(req, req.words, pc.run, pc.look, model=busy).solve()
        self.assertIn("Calculator shows 56.", line)  # what the tool showed, and no "could not do it"
        self.assertNotIn("could not do", line)


class OneMouth(ts.InTheLiveConversation):
    def job(self, line):
        req = self.turn("open Notepad", ("open_app", {"app_name": "notepad"}, res.ok("Opened.", "in front")))
        req.calls = [("open_app", {}, "Opened.", False)]

        async def work(*_a):
            return line
        said = []
        self.s._work_job = work
        self.s._have_said = lambda convo, text, recorded=False: said.append(text)

        async def go():
            with mock.patch.object(config, "SOLVER", True):
                self.c.held, self.c.held_text = [b"x" * 320], "I opened Notepad."
                self.s._release(self.p, self.c, lambda *_: None)
                self.assertEqual(len(self.p.written), 0)  # not one sound before the look
                await asyncio.gather(*self.c.checks)
        asyncio.run(go())
        return said

    def test_the_words_go_out_when_the_look_agrees(self):
        self.assertEqual(self.job(""), [])
        self.assertTrue(self.p.written)

    def test_else_only_the_loops_line_is_said(self):
        self.assertEqual(self.job("I could not finish this: open Notepad."), ["I could not finish this: open Notepad."])
        self.assertFalse(self.p.written)
        self.assertEqual(self.c.held_text, "")

    def test_a_look_up_alone_does_not_start_the_loop(self):
        req = self.turn("open Notepad", ("recall_facts", {"query": "name"}, res.ok("Travis", "read")))
        req.calls = [("recall_facts", {}, "ok", False)]
        with mock.patch.object(config, "SOLVER", True):
            self.assertFalse(self.s._to_judge(self.c))

    def test_an_answer_already_heard_is_not_given_twice(self):
        self.c.user_text = "What do you think about this matchup on my screen?"
        with mock.patch.object(config, "SOLVER", True):
            self.assertIsNone(self.s._unproven_way(self.c, "The Falcons are clearly winning."))

    def test_no_board_is_never_said_before_looking(self):
        self.c.user_text = "What's the best move for me here?"
        self.c.held, self.c.held_text = [b"x" * 320], "I would need to see a chess board on your screen."
        with mock.patch.object(config, "SOLVER", True):
            self.s._release(self.p, self.c, lambda *_: None)
        self.assertEqual((len(self.p.written), self.c.owed[0]), (0, live._SOLVE))

    def test_no_second_goodbye(self):
        self.c.user_text, self.c.held_text = "All right, I will close it myself.", "Understood."
        with mock.patch.object(config, "SOLVER", True), mock.patch.object(self.s, "_may_end", return_value=True):
            self.assertIn("say nothing more", self.s._control(self.c, {"action": "end"}, lambda *_: None))


for name in [n for n in dir(ts.race.Race) if n.startswith("test_")] + [n for n in dir(ts.InTheLiveConversation) if n.startswith("test_")]:
    setattr(OneMouth, name, OneMouth.__dict__.get(name))


if __name__ == "__main__":
    unittest.main()


class OneOwnerOneAnswer(ts.InTheLiveConversation):
    def test_googles_tools_do_not_run_once_the_loop_has_the_request(self):
        req = self.turn("open Notepad and type my name")
        req.taken, sent, ran = True, [], []

        class Session:
            async def send_tool_response(self, function_responses):
                sent.extend(function_responses)
        types = SimpleNamespace(FunctionResponse=lambda **kw: SimpleNamespace(**kw))
        call = SimpleNamespace(function_calls=[SimpleNamespace(name="pc_steps", id="1", args={})])
        self.c.session = None
        self.s._run_tool = lambda *a: ran.append(a)
        asyncio.run(self.s._on_tool_call(Session(), types, call, self.c))
        self.assertEqual((ran, len(sent)), ([], 1))
        self.assertEqual(self.s._voice_mode(self.c), "drop")

    def test_the_same_text_is_not_typed_into_a_second_window(self):
        req = request.Request("Open Notepad and type my name.")
        job = solver.Job(req, req.words, None, None)
        job.done = [("pc_type_window", {"window": "a - Notepad", "text": "Travis"}, res.ok("typed", "read"))]
        job.titles = ["*Untitled - Notepad"]
        self.assertIsNotNone(job.gate("pc_type_window", {"window": "*Untitled - Notepad", "text": "Travis"}))

    def test_words_that_got_nothing_back_are_answered(self):
        self.c.user_text, self.c.owed_since = "What is six times nine?", 100.0
        player = SimpleNamespace(busy=lambda: False)
        self.assertFalse(self.s._no_answer_yet(self.c, player, 101.0))
        self.assertTrue(self.s._no_answer_yet(self.c, player, 100.0 + 2 * self.s.no_answer_seconds))

    def test_nothing_written_after_goodbye_is_played(self):
        self.c.user_text, self.c.model_text = "All right, I will close it myself.", "Understood."
        self.s._may_end = lambda convo: True
        with mock.patch.object(config, "SOLVER", True):
            self.s._control(self.c, {"action": "end"}, lambda *_a: None)
        self.assertTrue(self.c.bye_said)


class FromTheSecondRun(unittest.TestCase):
    def test_our_last_line_is_not_said_a_second_time(self):
        told = "Seven times eight is fifty-six, and I've closed Notepad."
        self.assertTrue(live._said_again("Seven times eight is fifty-six,", told))
        self.assertFalse(live._said_again("I could not check that move.", told))

    def test_typing_goes_into_the_window_the_request_opened(self):
        req = request.Request("Open Notepad and type my name.")
        req.had = {"old.txt - Notepad"}
        job = solver.Job(req, req.words, None, None)
        job.titles = ["old.txt - Notepad", "*Untitled - Notepad"]
        self.assertIsNotNone(job.gate("pc_type_window", {"window": "old.txt - Notepad", "text": "Travis"}))
        job.worked = {"notepad"}
        self.assertIsNone(job.gate("pc_type_window", {"window": "*Untitled - Notepad", "text": "Travis"}))


class FromTheThirdRun(ts.InTheLiveConversation):
    def test_a_move_google_never_asked_the_engine_about_is_asked_by_the_pc(self):
        self.c.user_text = "What's the best move for me here?"
        self.s.tools = {"stockfish": lambda **_kw: res.ok("facts", "checked", say="Stockfish says knight to f3.")}
        self.s._run_tool = lambda name, args, req: self.s.tools[name](**args)

        async def go():
            self.assertTrue(self.s._ask_engine(self.c, lambda *_: None))
            await asyncio.gather(*self.c.checks)
        asyncio.run(go())
        self.assertEqual(self.c.truth, "Stockfish says knight to f3.")
        self.assertFalse(self.s._ask_engine(self.c, lambda *_: None))


class CloseMeansEveryWindowOfTheProgram(unittest.TestCase):
    def test_a_name_without_exe_finds_all_of_them(self):
        import ctypes

        from jarvis import winfocus
        from jarvis.dashboard import host
        with mock.patch.object(ctypes, "windll", mock.MagicMock(), create=True), \
                mock.patch.object(winfocus, "windows", lambda: [(1, "a - Notepad"), (2, "*Untitled - Notepad")]), \
                mock.patch("psutil.Process", lambda _pid: SimpleNamespace(name=lambda: "Notepad.exe")), \
                mock.patch("os.getpid", lambda: 999):
            self.assertEqual(host.Host.windows_of(None, "notepad"), [1, 2])


class LongSentenceWithAPause(unittest.TestCase):
    """2 January 09:56: every long sentence was cut off 5 s after its first pause."""

    def test_the_silent_line_counts_from_when_you_really_stop(self):
        r = replay.Replay(self)
        player = SimpleNamespace(busy=lambda: False)
        vad = SimpleNamespace(process=lambda x: 1.0 if x.any() else 0.0)
        start, block, cut = r.t, 512 / live.SEND_RATE, None
        for i in range(int(25 / block)):
            at = i * block
            talking = at < 2.0 or 2.7 <= at < 12.0
            r.t = start + at
            r.s._watch_speech(r.c, vad, (b"\x10\x10" if talking else b"\x00\x00") * 512)
            if r.s._unheard(r.c, player, r.t):
                cut = at
                break
        self.assertAlmostEqual(cut, 17.6, delta=0.2)

    def test_words_sent_again_are_written_once(self):
        r = replay.Replay(self)

        async def gone(*_a):
            pass

        async def opened(*_a, **_k):
            return SimpleNamespace(__aexit__=gone), r.c.session
        with mock.patch.object(r.s, "_open", opened), mock.patch.object(live, "live_config", lambda *a, **k: None):
            r.recv(said="I know how they got")
            r.c.cm, r.c.handle, r.c.lost = SimpleNamespace(__aexit__=gone), "token", "gone"
            r.s.transcribe = None
            r.c.spoke_at = r.t
            r.s._sent.append(bytes(3200))
            asyncio.run(r.s._reconnect(r.c, SimpleNamespace(), r.lines.append))
        self.assertTrue(r.c.again)
        r.recv(said="I know how they got in")
        r.settle()
        r.recv(text="Tell me.", data=b"\x08\x08" * 100)
        r.recv(turn_complete=True)
        self.assertEqual([line for line in r.lines if line.startswith("You:")], ["You: I know how they got in"])


class WordsWrittenDownLate(unittest.TestCase):
    """2 January: Google wrote "Close Jarvis app" after the job had run: one right line, then "I can't confirm it worked"."""

    def closing(self, late):
        r = replay.Replay(self)

        def system_action(action: str, target: str = ""):
            claims.note_close("ok", target)
            line = "Closed the app window. I am still here."
            return res.ok(line, "gone", say=line)
        r.s.tools["system_action"] = system_action
        with mock.patch.object(config, "SOLVER", True):
            if not late:
                r.recv(said="Close Jarvis app.")
            r.calls("system_action", action="close_program", target="Jarvis")
            r.recv(text="Closed the app window. I am still here.")
            if late:
                r.recv(said="Close Jarvis app.")
            r.recv(data=b"\x05\x05" * 100)
            r.recv(turn_complete=True)
            r.relay()
            r.settle()
        return [line for line in r.lines if line.startswith("Jarvis:")], len(r.p.queue)

    def test_one_line_one_sound_whenever_the_words_arrive(self):
        for late in (False, True):
            with self.subTest(late=late):
                self.assertEqual(self.closing(late), (["Jarvis: Closed the app window. I am still here."], 1))


class TheJudgeHearsExtraLines(unittest.TestCase):
    def fault(self, *lines, **kw):
        return realuse.mouth_fault("\n".join(f"Jarvis: {line}" for line in lines), **kw)

    def test_one_answer_is_fine(self):
        self.assertEqual(self.fault("On it.", "Click 'Save'? Shall I?", "Done, it is saved."), "")
        self.assertEqual(self.fault("Once upon a", cut_by_you=True), "")

    def test_a_second_line_a_doubt_or_a_broken_line_fails(self):
        self.assertIn("could not confirm", self.fault("Closed the app window.", claims.UNSURE))
        self.assertIn("broken off", self.fault("Stockfish says d3.", "I was unable to read"))
        self.assertIn("2 answers", self.fault("Stockfish says d3.", "Stockfish recommends d3."))


class AClaimWithNothingRun(unittest.TestCase):
    """2 January, run 53273737030: "I already closed it for you" got "I tried, but I can't confirm it worked" and "anything else."."""

    REMARK = "All right, I will close it myself."

    def turn(self, *pieces):
        r = replay.Replay(self)
        told = []
        r.c.session.send_realtime_input = lambda **kw: told.append(kw.get("text")) or asyncio.sleep(0)
        r.recv(said=self.REMARK)
        for i, piece in enumerate(pieces):
            r.recv(text=piece, data=bytes([i + 1, i + 1]) * 100)
        r.recv(turn_complete=True)
        return r, told

    def test_the_claim_is_dropped_to_its_end_and_google_is_asked_once(self):
        with mock.patch.object(config, "SOLVER", True):
            r, told = self.turn("I already closed it for you, ", "but let me know if you need ", "anything else.")
            self.assertEqual((r.p.queue, told), ([], [live._NO_CLAIM]))
            r.recv(text="All right, let me know.", data=b"\x09\x09" * 100)
            r.recv(turn_complete=True)
            r.relay()
            r.settle()
        self.assertEqual(len(r.p.queue), 1)
        self.assertEqual([x for x in r.lines if x.startswith("Jarvis:")], ["Jarvis: All right, let me know."])

    def test_a_second_claim_gets_one_plain_line_that_says_nothing_was_tried(self):
        with mock.patch.object(config, "SOLVER", True):
            r, told = self.turn("I already closed it for you.")
            r.recv(text="I closed it.", data=b"\x09\x09" * 100)
            r.recv(turn_complete=True)
        self.assertEqual((r.p.queue, told, r.c.truth), ([], [live._NO_CLAIM], claims.NOT_DONE))

    def test_an_ordinary_good_reply_is_spoken(self):
        with mock.patch.object(config, "SOLVER", True):
            r, told = self.turn("All right, ", "let me know if you need anything else.")
            r.settle()
        self.assertEqual((len(r.p.queue), told), (2, []))


class FromTheFullRun(unittest.TestCase):
    """2 January, full run 53276957474: each case with the words from its log."""

    def test_the_app_that_is_not_there_is_not_open_because_its_website_is(self):
        req = request.Request("Open League of Legends.")
        req.record("open_app", {"app_name": "League of Legends"}, res.failed("Nothing was opened: there is no installed app called 'League of Legends'.", "no_app"))
        req.record("open_website", {"url": "https://www.leagueoflegends.com/"}, res.ok("Opened it.", "sent"))
        self.assertEqual(claims.unproven(req, "League of Legends is open."), "act")
        self.assertIn("no installed app", claims.line(req, "act"))
        self.assertEqual(claims.unproven(req, "The League of Legends website is open."), "")

    def test_the_same_sentence_again_is_not_said_after_the_look(self):
        r = replay.Replay(self)
        req = r.c.request = request.Request("Get rid of it.")
        req.agreed, req.final = True, True
        req.spoken.append("The bicycle note has been deleted.")
        r.c.model_text = "The bicycle note has been deleted."
        r.recv(text="The bicycle note", data=b"\x05\x05" * 100)
        r.recv(text=" has been successfully deleted.", data=b"\x06\x06" * 100)
        self.assertEqual((r.c.model_text, r.p.queue), ("The bicycle note has been deleted.", []))

    def test_its_own_switch_is_never_written_or_said(self):
        r = replay.Replay(self)
        r.recv(said="Nothing else. You can go.")
        r.recv(text="Understood. ")
        r.recv(text="Calling `conversation_control`", data=b"\x05\x05" * 100)
        self.assertNotIn("conversation_control", r.c.model_text)
        self.assertEqual(r.p.queue, [])


class BusyAfterAFailure(ts.Base):
    def test_an_older_opened_is_not_repeated_once_a_later_action_failed(self):
        req = request.Request("Put on their newest video.")
        req.record("pc_open_link", {"number": "1"}, res.ok("Opened SIDEMEN AWARDS 2026.", "read"))
        req.record("open_website", {"url": "https://www.youtube.com/@Sidemen"}, res.failed("NOT DONE: a list of videos.", "list"))

        def busy():
            raise RuntimeError("no free model answered: 503 UNAVAILABLE")
        job = solver.Job(req, req.words, None, None)
        job._solve = busy
        self.assertNotIn("Opened", job.solve())


class SlowAnswerAndADeadPage(ts.InTheLiveConversation):
    def test_our_line_does_not_wait_for_an_answer_that_is_dropped(self):
        """2 January 09:30: written at :08, heard at :17, because it waited for Google's turn to end."""
        req = self.turn("Close Jarvis app.")
        req.final = True
        self.c.turn_done, self.c.answer.started = False, 1.0
        read = []

        class Reader:
            async def read(self, text, play, say):
                read.append(text)
        self.s._reader, self.s._player = Reader(), SimpleNamespace(busy=lambda: False)

        async def go():
            self.s._line_lock = asyncio.Lock()
            await asyncio.wait_for(self.s._line(self.c, "Closed the app window.", lambda *_a: None), 1.0)
        asyncio.run(go())
        self.assertEqual(read, ["Closed the app window."])


class PagesAndBusy(ts.Base):
    def test_a_bad_title_page_is_a_failed_way(self):
        from jarvis.tools import apps
        with mock.patch.object(apps.sight, "foreground_title", lambda: "Bad title - Wikipedia - Microsoft Edge"):
            self.assertTrue(apps._error_page("before"))

    def test_a_job_that_worked_does_not_sound_like_a_failure_when_google_is_busy(self):
        req = request.Request("Take me to python.org.")
        req.record("open_website", {"url": "https://www.python.org"}, res.ok("Opened it.", "sent", say="Opened it in the browser."))

        def busy():
            raise RuntimeError("no free model answered: 503 UNAVAILABLE")
        job = solver.Job(req, req.words, None, None)
        job._solve = busy
        self.assertEqual(job.solve(), "Opened it in the browser.")


class BoardAndPictureFromTheFullRun(ts.Base):
    def test_a_list_of_moves_is_not_the_move_asked_about(self):
        from jarvis.tools import chess_tool
        for said in ("e4 e5 Nf3 Nc6 Bc4 Nf6", "1. e4 e5 2. Nf3 Nc6 3. Bc4 Nf6"):
            self.assertGreater(len(chess_tool._MOVES.findall(said)), 2, said)
        for said in ("Nf3", "g1 f3", "e2 to e4", "O-O", "exd5"):
            self.assertLessEqual(len(chess_tool._MOVES.findall(said)), 2, said)

    def test_a_named_move_asks_for_the_engine(self):
        from jarvis import checkpoint
        self.assertTrue(checkpoint.asks_move("What about d4?"))
        self.assertFalse(checkpoint.asks_move("What is six times nine?"))

    def test_a_model_full_for_this_minute_is_passed_over(self):
        from jarvis import rate, screenread
        for _ in range(15):
            rate.sent("gemini-3.5-flash-lite")
        self.assertEqual(rate.free(["gemini-3.5-flash-lite", "gemini-helium"]), ["gemini-helium"])
        calls = []

        def call(model):
            calls.append(model)
            return "read"
        self.assertEqual(screenread.first_answer(call, ["gemini-3.5-flash-lite", "gemini-helium"], 1.0), "read")
        self.assertEqual(calls, ["gemini-helium"])


class TheNewestVideoStays(ts.Base):
    WORDS = "Go to the Side Men channel on YouTube and put on their newest video."

    def test_the_video_is_not_left_to_prove_the_channel(self):
        """2 January 11:19: the link opened the newest video, and the loop then opened the channel page over it."""
        req = request.Request(self.WORDS)
        req.record("open_website", {"url": "https://www.youtube.com/@Sidemen/videos"},
                   res.partial("Opened it. NOT DONE: a list.", "not_playing_yet", say="The video is not playing yet."))
        req.record("pc_open_link", {"number": "1", "address_has": "watch"}, res.ok("ok", "opened"))
        pressed, asked = [], []

        def model(prompt):
            asked.append(prompt)
            return json.dumps({"goals": [{"part": "Go to the Side Men channel on YouTube", "proof": {"kind": "open", "name": "Side Men"}},
                                         {"part": "and put on their newest video.", "proof": {"kind": "shows", "text": "Sidemen - YouTube"}}]})
        job = solver.Job(req, self.WORDS, lambda n, a: pressed.append(n),
                         lambda w="": ("BIGGEST NIGHT - YouTube - Microsoft Edge", ["BIGGEST NIGHT - YouTube - Microsoft Edge"],
                                       res.ok("SIDEMEN 22M subscribers", "read")), model=model)
        self.assertEqual(job.solve(), "")
        self.assertEqual((pressed, len(asked)), ([], 1))

    def test_a_name_written_as_two_words_finds_its_window(self):
        self.assertTrue(solver._matches("Side Men", "Sidemen - YouTube - Microsoft Edge"))
        self.assertTrue(solver._named({"side", "men"}, "Sidemen - YouTube - Microsoft Edge"))
        self.assertFalse(solver._matches("Notepad", "Calculator"))

    def test_three_answers_that_change_nothing_end_it(self):
        """The same run asked the model eleven more times."""
        req, steps = request.Request("open their main channel"), []

        def model(prompt):
            if '"goals"' in prompt:
                return json.dumps({"goals": [{"part": "open their main channel", "proof": {"kind": "open", "name": "Main"}}]})
            steps.append(1)
            return json.dumps({"action": "pc_scroll", "args": {"direction": "down", "target": "Elsewhere"}})
        job = solver.Job(req, req.words, lambda n, a: res.refused("no", "own_window"),
                         lambda w="": ("Edge", ["Edge"], res.ok("text", "read")), model=model)
        self.assertIn("could not finish", job.solve())
        self.assertEqual(len(steps), 3)

    def test_notepad_closed_by_the_fast_way_is_not_opened_again(self):
        words = "Open Notepad and type my name, then close Notepad."
        req = request.Request(words)
        req.record("open_app", {"app_name": "notepad"}, res.ok("Opened.", "window"))
        req.record("pc_type_window", {"window": "Notepad", "text": "Thato"}, res.ok("Typed.", "shown"))
        req.record("system_action", {"action": "close_program", "target": "notepad"}, res.ok("Closed.", "gone"))
        pressed = []

        def model(prompt):
            return json.dumps({"goals": [{"part": "Open Notepad", "proof": {"kind": "open", "name": "Notepad"}},
                                         {"part": "and type my name,", "proof": {"kind": "shows", "window": "Notepad", "text": "Thato"}},
                                         {"part": "then close Notepad.", "proof": {"kind": "gone", "name": "Notepad"}}]})
        job = solver.Job(req, words, lambda n, a: pressed.append(n), lambda w="": ("Desktop", ["Desktop"], res.ok("", "read")), model=model)
        job.solve()
        self.assertEqual(pressed, [])


class TheLoopWaitsForGooglesTool(ts.InTheLiveConversation):
    def test_it_does_not_look_while_a_tool_of_googles_is_running(self):
        req = self.turn("Put on their newest video.")
        self.c.tools_active, made = 1, []

        class Job:
            def __init__(j, *a, **k):
                made.append(self.c.tools_active)

            def solve(j):
                return ""

        async def go():
            async def finish():
                await asyncio.sleep(0.2)
                self.c.tools_active = 0
            with mock.patch.object(solver, "Job", Job):
                await asyncio.gather(self.s._work_job(SimpleNamespace(), self.c, req.words, lambda *_: None), finish())
        asyncio.run(go())
        self.assertEqual(made, [0])
