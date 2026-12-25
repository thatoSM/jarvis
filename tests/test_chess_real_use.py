"""Sentences from real use of the coach (23 December), word for word: misheard names, the coach off, no picture advice,
two hearings, why, ties, recaptures, half sentences, and the first move on the Spar page."""
import asyncio
import shutil
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import chess
import chess.engine

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import checkpoint, chesscoach, chesspage, chesstalk, config, features, live, localcmd, names, screenread, sight, stopflag

STOCKFISH = shutil.which("stockfish") or shutil.which("/usr/games/stockfish")
HEAD = "Spar\nStockfish 10:00\nYou 10:00\nAbandon and start the next game Rematch this line Resign\n"
FEN = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 41"
TITLE = "Opening repertoire drill - Google Chrome"


def spar(moves):
    return HEAD + moves + "\nPlan: castle early"


class FeatureNames(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", False)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(names.forget_question)
        patch = mock.patch.object(chesscoach, "engine_path", lambda: "stockfish")
        patch.start()
        self.addCleanup(patch.stop)

    def say(self, words):
        return checkpoint.local(localcmd.try_local(words))

    def test_chess_code_asks_and_takes_yes(self):
        self.assertEqual(self.say("Turn on Chess Code"), "Turn on the chess coach?")
        self.assertFalse(features.on("chess"))
        self.assertIn("Chess coach is on", self.say("Yes."))
        self.assertTrue(features.on("chess"))

    def test_unrelated_names_are_not_offered(self):
        features.set_on("control", False)  # on by default now; here only the coach's own offers are checked
        self.addCleanup(features.set_on, "control", True)
        for words in ("turn on the lights", "turn on dark mode", "switch off wifi", "turn on bluetooth"):
            self.assertIsNone(features.try_local(words, words), words)

    def test_off_says_so_and_offers(self):
        for words in ("I'm going to push the d pawn", "Is knight C3 okay?", "What's the best move?", "Should I take on e5 with the knight?"):
            names.forget_question()
            self.assertEqual(self.say(words), "The chess coach is off, so I cannot judge chess moves. Turn on the chess coach?", words)
        self.assertIn("Chess coach is on", self.say("yes"))

    def test_off_leaves_ordinary_talk_alone(self):
        for words in ("open chess.com", "set a timer for a 4 minute egg", "who invented chess", "why is the sky blue", "print it on a4"):
            self.assertIsNone(features.try_local(words, words), words)


class NoModelAdvice(unittest.TestCase):
    def test_gemini_never_claims_stockfish_or_judges(self):
        for said in ("With Stockfish analysing alongside me, that looks strong.", "Great move!", "Knight to f3 is what I would do.",
                     "You could play Nf3 here."):
            self.assertIn(checkpoint.NO_CHESS, checkpoint.sentence(None, said), said)
        self.assertEqual(checkpoint.sentence(None, "The queen is visiting Paris."), "The queen is visiting Paris.")
        self.assertIn("never judge", config.system_prompt())

    def test_screen_tools_give_no_move_advice(self):
        def ask(*_):
            raise AssertionError("a picture was taken")
        for title, want in (("Play someguy (1500) • lichess.org - Google Chrome", chesspage.PERSON),
                            ("Play Stockfish level 3 • lichess.org", chesspage.CHESS_PICTURE),
                            ("Opening repertoire drill - Google Chrome", chesspage.CHESS_PICTURE)):
            reply = screenread.read_screen("what is on the screen", grab=ask, ask=ask, title=lambda: title)
            self.assertEqual(reply.say, want, title)
            self.assertTrue(sight.is_sensitive(title))
        reply = screenread.read_screen("what's the best move on the screen", grab=ask, ask=ask, title=lambda: "Photos")
        self.assertEqual(reply.say, chesspage.CHESS_PICTURE)

    def test_screen_list_hides_the_moves(self):
        out = chesspage.without_moves(f'(10,20) text "1. e4 e5 2. Nf3" (30,40) button "Resign" FEN {FEN}')
        self.assertNotIn("Nf3", out)
        self.assertNotIn(FEN, out)
        self.assertIn('button "Resign"', out)


class FileTakes(unittest.TestCase):
    def test_c_takes_is_the_c_pawn(self):
        board = chess.Board("r1bk3r/1p3p2/pR1Pp1pp/8/2B2P2/3p3N/P1P3PP/2B1K2R w K - 0 21")
        self.assertEqual(chesscoach.parse_move("c takes d3", board), [chess.Move.from_uci("c2d3")])

    def test_walking_past_a_mate_in_one_is_never_best(self):
        board = chess.Board("2r5/q4p1k/4pQ1P/6P1/8/4R1P1/8/5NK1 w - - 1 41")
        mate, move = chess.Move.from_uci("f6g7"), chess.Move.from_uci("g1g2")
        lines = [(mate, chess.engine.Mate(1), [mate]), (move, chess.engine.Cp(3500), [move])]
        self.assertEqual(chesscoach.label(board, move, lines, chess.engine.Cp(3500), [move]), "missed win")

    def test_a_rook_promotion_when_you_say_so(self):
        board = chess.Board("8/6P1/8/8/8/8/k7/4K3 w - - 0 1")
        self.assertEqual(chesscoach.parse_move("pawn to g8", board), [chess.Move.from_uci("g7g8q")])
        self.assertEqual(chesscoach.parse_move("pawn to g8 making a rook", board), [chess.Move.from_uci("g7g8r")])

    def test_the_spar_list_ends_before_the_opponent_box(self):
        below = "\nOPPONENT\nStockfish 1320 (1333)\nItalian vs 3...Bc5\nyou were +6.3 here on move 10. "
        self.assertEqual(chesspage.read("", HEAD + below).board.fen(), chess.STARTING_FEN)
        self.assertEqual(chesspage.read("", HEAD + f"Start position: {FEN}{below}").board.fen(), FEN)


class FirstMove(unittest.TestCase):
    def test_a_started_game_with_no_moves_is_the_normal_start(self):
        self.assertEqual(chesspage.read("", HEAD + "Plan").board.fen(), chess.STARTING_FEN)

    def test_a_win_it_game_keeps_its_own_start(self):
        self.assertEqual(chesspage.read("", HEAD + f"Start position: {FEN}\nPlan").board.fen(), FEN)
        with self.assertRaises(chesspage.Unclear):
            chesspage.read("", HEAD + "Now win it against Stockfish. Plan")

    def test_before_you_start_there_is_nothing_to_judge(self):
        with self.assertRaises(chesspage.Unclear):
            chesspage.read("", "Spar\nStart the game Rematch this line Resign\n")


class Sentences(unittest.TestCase):
    def setUp(self):  # the coach only does anything over a chess page
        patch = mock.patch.object(sight, "foreground_title", lambda: "Analysis board • lichess.org - Google Chrome")
        patch.start()
        self.addCleanup(patch.stop)

    def test_all_chess_talk_is_the_coachs_while_on(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        for words in ("I'm going to push the d pawn", "is knight c3 okay", "is that good or brilliant", "what's the best move",
                      "should I take on e5", "Okay, I played bishop on f1 to d3", "The bishop on c is blocked",
                      "My move is pawn on d4 to d5", "my move is", "show me the line"):
            if words == "show me the line":
                continue  # only after a verdict
            self.assertTrue(chesscoach.owns(words), words)
        for words in ("open chess.com", "what time is it", "tell me a joke"):
            self.assertFalse(chesscoach.owns(words), words)

    def test_why_within_five_minutes_also_with_my_reason(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        with mock.patch.dict(chesscoach._last, {"at": time.monotonic(), "board": chess.Board()}):
            for words in ("Why, though? I thought it controls the centre.", "why not", "but why is that"):
                self.assertIs(chesscoach._ask(chesscoach._plain(words), words).func, chesscoach.why, words)
        self.assertFalse(chesscoach.owns("why is the sky blue"))

    def test_my_move_is_waits_for_the_rest(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        for words in ("My move is", "My move is...", "my move is the", "I'm going to play, um"):
            reply = localcmd.try_local(words)
            self.assertTrue(reply.silent, words)
            self.assertEqual(str(reply), "", words)


@unittest.skipUnless(STOCKFISH, "no Stockfish here")
class Judged(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach._forget)
        self.addCleanup(names.forget_question)
        self.moves = "1. e4 e5 2. Nf3 Nc6"
        for patch in (mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH), mock.patch.object(sight, "foreground_title", lambda: TITLE),
                      mock.patch.object(chesscoach, "page", lambda fresh=False: ("Opening repertoire drill - Google Chrome", spar(self.moves)))):
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, words):
        return checkpoint.local(localcmd.try_local(words))

    def test_first_move_as_white(self):
        self.moves = ""
        self.assertNotIn("cannot", self.say("my move is pawn to d4"))

    def judged(self):
        return chesscoach._last["mine"][0].uci()

    def test_this_pc_heard_it_when_google_did_not(self):
        self.moves = "1. d4 Nf6"
        job = chesscoach.heard("My mouth is on 2425", "My move is pawn on d4 to d5")
        self.assertTrue(checkpoint.local(job()))
        self.assertEqual(self.judged(), "d4d5")
        self.assertIsNone(chesscoach.heard("open calculator", "open calculator"))

    def test_two_different_legal_moves_ask_which(self):
        job = chesscoach.heard("my move is pawn to d4", "my move is pawn to d3")
        self.assertEqual(checkpoint.local(job()), "Pawn to d4 or Pawn to d3?")
        self.say("the second")
        self.assertEqual(self.judged(), "d2d3")

    def test_i_played_is_judged(self):
        self.moves = "1. e4 e5 2. Nf3 Nc6 3. Bd3 Nf6"
        first = self.say("Okay, I played bishop on f1 to d3")
        self.assertEqual(self.judged(), "f1d3")
        self.assertEqual(self.say("is that good or brilliant"), first)

    def test_a_recapture_is_best_at_most_and_takes_back(self):
        self.moves = "1. d4 Nf6 2. c4 e6 3. Nc3 Bb4 4. e3 O-O 5. Bd3 Bxc3+"
        said = self.say("my move is pawn takes c3")
        self.assertEqual(self.judged(), "b2c3")
        self.assertNotIn("wins", said)
        for word in ("Great", "Brilliant", "wins a knight"):
            self.assertNotIn(word, said)

    def test_a_tie_is_just_as_good(self):
        board = chess.Board()
        lines = [(chess.Move.from_uci("e2e3"), chess.engine.Cp(30), [chess.Move.from_uci("e2e3")])]
        score = chess.engine.Cp(15)
        with mock.patch.object(chesscoach, "lines_for", lambda _b: lines), \
                mock.patch.object(chesscoach, "score_for", lambda _b, m: (score, [m], chess.engine.Cp(30))):
            said = str(chesscoach.judge(board, chess.Move.from_uci("g1f3")))
        self.assertEqual(said, "Good. It brings a piece into the game.")
        self.assertEqual(chesscoach._stats()["last"], board.fen())

    def test_why_is_the_idea_and_its_drawback(self):
        board = chess.Board("rnbqkbnr/ppp1pppp/8/3p4/3P4/8/PPP1PPPP/RNBQKBNR w KQkq - 0 2")
        e3 = chess.Move.from_uci("e2e3")
        self.assertEqual(chesscoach.drawback(board, e3), "shuts in the c1 bishop")
        self.assertIn("supports d4", chesscoach.purpose(board, e3))

    def test_a_remark_about_a_piece_is_about_the_verdict(self):
        self.say("my move is pawn to d4")
        said = self.say("The bishop on c is blocked")
        self.assertIn("pawn to d4", said.lower())


@unittest.skipUnless(STOCKFISH, "no Stockfish here")
class Exchanges(unittest.TestCase):
    def test_a_line_that_stops_mid_exchange_is_no_sacrifice(self):
        board = chess.Board("rnbqkb1r/ppp1pp1p/5np1/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq - 0 4")  # Grunfeld, before 4. cxd5
        line = [chess.Move.from_uci(u) for u in ("c4d5", "f6d5", "e2e4", "d5c3", "b2c3")]
        for stop in (1, 4, 5):
            self.assertFalse(chesscoach.sacrifices(board, line[:stop]), line[:stop])

    def test_a_piece_given_for_a_pawn_still_is_one(self):
        board = chess.Board("r1bq1rk1/pppp1ppp/2n2n2/2b1p3/2B1P3/3P1N2/PPP2PPP/RNBQ1RK1 w - - 0 6")
        line = [chess.Move.from_uci(u) for u in ("c4f7", "f8f7", "f3g5")]
        self.assertTrue(chesscoach.sacrifices(board, line[:2]))


@unittest.skipUnless(STOCKFISH, "no Stockfish here")
class StalePage(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach._forget)
        self.addCleanup(names.forget_question)
        self.old, self.new, self.reads = "1. d4 Nf6 2. c4 g6 3. Nc3 d5 4. cxd5", None, []

        def page(fresh=False):
            self.reads.append(fresh)
            return "Opening repertoire drill - Google Chrome", spar(self.new if fresh and self.new else self.old)
        for patch in (mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH), mock.patch.object(chesscoach, "page", page),
                      mock.patch.object(sight, "foreground_title", lambda: TITLE)):
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, words):
        return checkpoint.local(localcmd.try_local(words))

    def test_an_illegal_move_reads_the_page_again(self):
        self.new = self.old + " Nxd5 5. e4 Nxc3"
        self.say("pawn on b2 takes knight on c3")
        self.assertEqual(chesscoach._last["mine"][0].uci(), "b2c3")
        self.assertIn(True, self.reads)

    def test_still_not_fitting_never_says_illegal(self):
        self.assertEqual(self.say("pawn on b2 takes knight on c3"),
                         "I can't see the latest board.")


class LiveEars(unittest.TestCase):
    """Coach on: nothing of Gemini's is heard or run until this PC has heard the sentence too."""

    def setUp(self):
        stopflag.clear()
        self.addCleanup(stopflag.clear)
        self.done, self.written = [], []
        self.s = live.LiveSession()
        self.c = live._Convo(time.monotonic)
        self.s._player = self.p = NS(write=self.written.append, clear=lambda: None, busy=lambda: False)
        self.s.local_matcher = lambda text: False
        self.s.local_handler = lambda text: None
        self.s.local_speak = self.done.append

    def run_sentence(self, google, mine, job):
        self.s.coach = NS(listening=lambda: True, owns=lambda _t: False, for_him=chesstalk.is_for_him, heard=lambda g, m: job if m == mine else None)
        self.s.transcribe = lambda _audio: mine
        self.s._recent.append(b"\0\0" * 512)

        def content(**kw):
            base = dict(interrupted=False, turn_complete=False, input_transcription=None, output_transcription=None, model_turn=None)
            return NS(**{**base, **kw})

        async def go():
            turn = NS(parts=[NS(inline_data=NS(data=b"\0\0" * 100))])
            await self.s._on_content(content(input_transcription=NS(text=google)), self.p, self.c, lambda *_: None)
            await self.s._on_content(content(output_transcription=NS(text="Sure."), model_turn=turn), self.p, self.c, lambda *_: None)
            self.assertEqual(self.written, [], "held while we listen")
            await self.s._on_content(content(turn_complete=True), self.p, self.c, lambda *_: None)
            for _ in range(200):
                if not self.c.tool_tasks:
                    break
                await asyncio.sleep(0.01)
        asyncio.run(go())

    def test_a_chess_sentence_is_taken_and_gemini_is_never_heard(self):
        self.run_sentence("My mouth is on 2425", "My move is pawn on d4 to d5", lambda: "Best: pawn to d5 is the move.")
        self.assertEqual((self.written, self.done), ([], ["Best: pawn to d5 is the move."]))

    def test_anything_else_is_played_once_heard(self):
        self.run_sentence("tell me a joke", "tell me a joke too", None)
        self.s.coach = None
        self.assertEqual(len(self.written), 1)


class OneHearingIsEnough(unittest.TestCase):
    """Google's words give one legal move: this PC does not hear the sentence a second time."""
    setUp = LiveEars.setUp

    def test_no_second_hearing(self):
        def listen(_audio):
            raise AssertionError("listened again")
        self.s.coach = NS(listening=lambda: True, owns=lambda _t: False, for_him=chesstalk.is_for_him,
                          sure=lambda _g: lambda: "Best: pawn to d5 is the move.", heard=lambda g, m: None)
        self.s.transcribe = listen
        self.s._recent.append(b"\0\0" * 512)

        async def go():
            await self.s._on_content(NS(interrupted=False, turn_complete=False, input_transcription=NS(text="my move is pawn to d5"),
                                        output_transcription=None, model_turn=None), self.p, self.c, lambda *_: None)
            await self.s._on_content(NS(interrupted=False, turn_complete=True, input_transcription=None, output_transcription=None,
                                        model_turn=None), self.p, self.c, lambda *_: None)
            for _ in range(200):
                if not self.c.tool_tasks:
                    break
                await asyncio.sleep(0.01)
        asyncio.run(go())
        self.assertEqual(self.done, ["Best: pawn to d5 is the move."])


class Words(unittest.TestCase):
    def test_chatter_is_not_for_him(self):
        for words in ("hang on I'm eating", "yeah so anyway my brother came by", "hmm let me think"):
            self.assertFalse(chesstalk.is_for_him(words), words)
        for words in ("what time is it", "open notepad", "Jarvis are you there", "is knight c3 okay", "yes"):
            self.assertTrue(chesstalk.is_for_him(words), words)

    def test_spoken_squares(self):
        self.assertIn("d4", chesstalk.normalise("pawn on D four"))


if __name__ == "__main__":
    unittest.main()
