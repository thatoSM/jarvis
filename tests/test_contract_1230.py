"""30 December, his words are the contract: what you said is checked before a tool runs, before a sentence is spoken and before
the line closes. Each case failed in a real run or on the PC."""
import asyncio
import os
import subprocess
import time
import sys
import types
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import chess

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))
import test_live_race as race
from jarvis import checkpoint, chesspage, request, result as res, sight, stockfish as engine
from jarvis.humantest import realuse
from jarvis.tools import apps, chess_tool, links, pc

MOVE = "I just checked, and the recommended move remains advancing your pawn to d3."


class TheLine(race.Race):
    def heard(self, words):
        self.c.user_text = words
        self.s.judge = lambda *_: None  # the side question has no answer (504 in the run)

    def test_a_question_is_never_a_goodbye(self):
        self.heard("What's the best move for me here?")
        self.s._control(self.c, {"action": "end"}, lambda *_: None)
        self.assertFalse(self.c.ending)

    def test_the_models_end_alone_is_only_a_guess(self):
        for words in ("I'm tired.", "Awesome.", "Only to find new problems."):
            self.heard(words)
            self.s._control(self.c, {"action": "end"}, lambda *_: None)

            async def go():
                self.s._ask_ending(self.c, lambda *_: None)
                self.c.turn_no, self.c.user_text = self.c.turn_no + 1, ""  # his "goodbye" turn has finished
                await asyncio.gather(*self.c.checks)
            asyncio.run(go())
            self.assertFalse(self.c.ending, words)

    def test_asking_to_stop_can_still_end_it(self):
        self.heard("Can we stop here?")
        self.assertTrue(self.s._may_end(self.c))
        self.assertFalse(checkpoint.is_question("Can we stop here?"))

    def test_a_plain_goodbye_still_closes_at_once(self):
        self.heard("That will be all. Thank you.")
        self.s._control(self.c, {"action": "end"}, lambda *_: None)
        self.assertTrue(self.c.ending)

    def test_the_side_question_is_asked_about_the_last_sentence(self):
        asked = []
        self.heard("No, I meant open Jaws. Well, I don't want to keep fixing you bit by bit.")
        self.s.judge = lambda words, history: asked.append((words, history)) or False

        async def go():
            self.s._ask_ending(self.c, lambda *_: None)
            await asyncio.gather(*self.c.checks)
        asyncio.run(go())
        self.assertEqual(asked[0][0], "Well, I don't want to keep fixing you bit by bit.")
        self.assertIn(("user", "No, I meant open Jaws."), asked[0][1])


class AVerdict(unittest.TestCase):
    def test_none_without_the_engine(self):
        self.assertTrue(checkpoint.unproven_verdict(None, "What's the best move for me here?", MOVE))
        failed = request.Request("I want to play d4, is that good?")
        failed.record("stockfish", {"move": "d4"}, res.failed("unreadable", "no_board"))
        self.assertTrue(checkpoint.unproven_verdict(failed, failed.words, "d4 is a great move."))

    def test_one_is_given_after_it_answered_for_that_move(self):
        req = request.Request("I want to play d4, is that good?")
        req.record("stockfish", {"move": "d4"}, res.ok("Best.", "checked"))
        self.assertFalse(checkpoint.unproven_verdict(req, req.words, "d4 is a good move."))
        self.assertTrue(checkpoint.unproven_verdict(req, "Is e4 a good move?", "e4 is a good move."))

    def test_talk_about_chess_is_left_alone(self):
        self.assertFalse(checkpoint.unproven_verdict(None, "How does a knight move?", "A knight moves in an L shape."))

    def test_i_want_to_play_is_a_question(self):
        self.assertTrue(checkpoint.is_question("I want to play D4, is that good?"))
        self.assertFalse(checkpoint.is_question("I want you to open it, is that good?"))


class NothingIsHeardOverAPersonsGame(race.Race):
    TITLE = "Your turn - Play Somebody (1500) \u2022 lichess.org - Google Chrome"
    VERDICT = "Still holding with Stockfish's analysis, pushing your pawn to d3 remains the recommended best move."

    def ask(self, words):
        self.hear(words)
        with mock.patch.object(sight, "foreground_title", lambda: self.TITLE):
            self.gemini(data=b"\0\0" * 100)  # his voice comes before its words
            self.gemini(text=self.VERDICT)
            self.gemini(turn_complete=True)

    def test_not_one_sound_and_the_refusal_is_kept(self):
        played = []
        self.s._play = lambda data, *a, **k: played.append(data)
        self.c.last_voice_at = self.t - 30
        self.ask("What's the best move for me here?")
        self.assertEqual(played, [])
        self.assertEqual(self.c.truth, checkpoint.NO_CHESS)

    def test_the_refusal_is_kept_when_the_verdict_was_already_streaming(self):
        self.ask("Anything good here?")
        self.assertEqual(self.c.truth, checkpoint.NO_CHESS)


class AGameAgainstAPerson(unittest.TestCase):
    def test_it_stays_one_until_the_page_changes(self):
        url = "https://www.chess.com/game/live/123456"
        self.addCleanup(setattr, chesspage, "_person_page", ("", None))
        title = "Analysis Board - Chess.com - Google Chrome"
        self.assertEqual(chesspage.engine_refusal(title, url=url), chesspage.PERSON)
        self.assertEqual(chesspage.engine_refusal(title), chesspage.PERSON)  # the address could not be read this time
        self.assertEqual(chesspage.engine_refusal("News - Google Chrome"), "")


class TheSum(unittest.TestCase):
    def test_other_numbers_are_not_typed(self):
        words = "Open the calculator, when it's ready work out seven times eight in it."
        self.assertTrue(pc._other_numbers(words, "7*7="))
        self.assertEqual(pc._other_numbers(words, "7*8="), "")
        self.assertEqual(pc._other_numbers("Now add eight to that.", "+8="), "")
        for said, keys in (("Work out 100 minus 45", "100-45="), ("Work out 7 times 8, then set a timer for 10 minutes", "7*8="),
                           ("Open two tabs and work out 12 times 13", "12*13=")):
            self.assertEqual(pc._other_numbers(said, keys), "", said)
        self.assertEqual(pc._other_numbers("What is 15% of 80?", "80*15/100="), "")


class Newest(unittest.TestCase):
    def test_number_one_counts_only_on_the_list_by_date(self):
        words = "Play their newest video."
        for url in ("https://www.youtube.com/results?search_query=sidemen", "https://www.youtube.com/", "https://www.youtube.com/@Sidemen"):
            self.assertTrue(apps.one_item_not_a_list(url, words), url)
        self.assertFalse(apps.one_item_not_a_list("https://www.youtube.com/@Sidemen/videos", words))
        self.assertFalse(apps.one_item_not_a_list("https://www.youtube.com/results?search_query=x", "Play the first result."))


class TheFirstVideoIsTheNewest(unittest.TestCase):
    def test_the_sixth_on_the_list_is_not_taken_for_it(self):
        url, words = "https://www.youtube.com/@Sidemen/videos", "Play the most recent Sidemen video."
        rows = [{"i": i, "name": f"Video {i}", "url": f"https://www.youtube.com/watch?v={i}"} for i in range(1, 8)]
        opened = []
        with mock.patch.object(links.sight, "foreground_title", lambda: "Sidemen - YouTube"), \
                mock.patch.object(links.winfocus, "is_browser", lambda t: True), mock.patch.object(links.winfocus, "front", lambda: 1), \
                mock.patch.object(links.uia, "links", lambda h: {"url": url}), mock.patch.object(links, "_page_links", lambda h: rows), \
                mock.patch.object(links.uia, "follow", lambda h, i: opened.append(i) or True), \
                mock.patch.object(links, "_there", lambda link, before: "A video"), \
                mock.patch.object(links.intent, "heard", lambda: words):
            links.pc_open_link(number=6, address_has="/watch")
        self.assertEqual(opened, [1])
        self.assertFalse(apps.first_is_the_newest(url, "Play the second newest video."))


class WhyHasAnAnswer(unittest.TestCase):
    def test_the_facts_say_what_the_move_does(self):
        said = engine.reason(chess.Board(), chess.Move.from_uci("d2d4"))
        self.assertIn("pawn on d4 then covers", said)
        self.assertIn("e5", said)


class OnePictureIsNotTheLastWord(unittest.TestCase):
    def test_an_impossible_position_is_read_again(self):
        reads = []

        def read(side, grab, ask, computer=False):
            reads.append(1)
            if len(reads) == 1:
                raise ValueError("the position read from the picture is not a possible one")
            return chess.Board(), "Read."
        with mock.patch.object(chess_tool, "_front", lambda: (1, "board")), mock.patch.object(chess_tool, "_from_page", lambda *a: None), \
                mock.patch.object(chess_tool, "_from_picture", read), mock.patch.object(chess_tool.sight, "picture_block", lambda t: ""), \
                mock.patch.object(chess_tool.engine, "facts", lambda board, move: ("Facts.", "e4")):
            out = chess_tool.stockfish("e4")
        self.assertEqual((len(reads), res.of(out).status), (2, res.OK))


class TheCamera(race.Race):
    def test_a_finished_look_is_said_after_google_ends_its_turn(self):
        self.c.user_text = "What's on the camera right now?"
        self.c.last_user_text_at = self.t - 1
        said = []
        self.s._have_said = lambda convo, line, recorded=False: said.append(line)

        def look(name, args, req):
            self.c.turn_no += 1  # Google ended its turn while the camera was looking
            return res.ok("A stop sign.", "seen")
        self.s._run_tool = look
        asyncio.run(self.s._look_for_him(self.c, lambda *_: None))
        self.assertEqual(said, ["A stop sign."])


class HalfASentence(race.Race):
    def waited(self, words, quiet):
        self.c.user_text = words
        self.c.waiting, self.c.waiting_since, self.c.last_voice_at = [b"\0\0"], self.t - quiet, self.t - quiet
        played = []
        self.s._play = lambda *a, **k: played.append(1)
        self.s._flush_waiting(self.c, self.p, lambda *_: None)
        return bool(played)

    def test_it_is_waited_for_longer_and_then_answered(self):
        self.assertFalse(self.waited("Can you open the", 3.0))
        self.assertTrue(self.waited("Can you open the", 6.0))  # nothing more came: never silence

    def test_a_whole_sentence_is_not_taken_for_half_of_one(self):
        for words in ("What time does the shop open", "Is the window open", "That was close."):
            self.assertTrue(self.waited(words, 3.0), words)


class TheTestItself(unittest.TestCase):
    def test_the_name_is_in_the_prompt_of_group_today(self):
        code = ("import sys, types; sys.modules.setdefault('sounddevice', types.ModuleType('sounddevice')); "
                "sys.argv = ['x', '--group', 'today']; import jarvis.humantest.realuse; from jarvis import config; "
                "sys.exit(0 if 'Travis' in config.SYSTEM_PROMPT else 1)")
        env = {k: v for k, v in os.environ.items() if k != "JARVIS_USER_NAME"}
        self.assertEqual(subprocess.run([sys.executable, "-c", code], env=env, cwd=Path(__file__).parents[1], timeout=120).returncode, 0)

    def test_a_spoken_time_is_read_as_a_time(self):
        said = "It is eight twenty two in the morning."
        ctx = NS(answer=said, log="[tool] get_time {} -> Wednesday 30 December 2026, 08:22.")
        self.assertTrue(realuse.clock_now(ctx)[0])
        self.assertFalse(realuse.clock_now(NS(answer="It is eight forty.", log=ctx.log))[0])

    def test_understanding_is_not_a_claim(self):
        for words in ("Understood.", "I understand your frustration with these hiccups."):
            self.assertEqual(realuse.claim_in(words), "", words)
        self.assertTrue(realuse.claim_in("Understood, I closed it."))


for case in (TheLine, TheCamera, HalfASentence, NothingIsHeardOverAPersonsGame):
    for name in [n for n in dir(race.Race) if n.startswith("test_") and n not in case.__dict__]:
        setattr(case, name, None)  # those run in their own file
del race, case

if __name__ == "__main__":
    unittest.main()
