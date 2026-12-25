"""Real "why?" questions to the coach, wrong claims included: every answer has to be about what was asked, and what it says
about the board has to be true. The sentences marked (real) were said to the coach on 23 December."""
import shutil
import time
import unittest
from unittest import mock

import chess
import chess.engine

import test_commands  # noqa: F401  (installs the offline fakes)

from spar_title import spar_title
from jarvis import checkpoint, chesscoach, chesswhy, features, localcmd, names, sight

STOCKFISH = shutil.which("stockfish") or shutil.which("/usr/games/stockfish")
TITLE = "Opening repertoire drill - Google Chrome"
SLAV = "1. d4 d5 2. c4 c6"
SCAN = "1. e4 d5 2. exd5 Nf6 3. c4 c6"
ITAL = "1. e4 e5 2. Nf3 Nc6 3. Bc4 Bc5"
OPEN = "1. e4 e5"

# (moves so far, your move, [(what you say, what the answer must contain)])
QUESTIONS = [
    (SLAV, "my move is bishop on c1 to e3", [
        ("Why, though? Because the bishop on C to E3 also defends the pawn. That's already defended.",  # (real)
         r"^You're right: your pawn on d4 is already defended by your queen on d1"),
        ("why", r"(?i)bishop .*e3|bishop to e3"),
        ("is the pawn on d4 defended", r"^You're right: your pawn on d4 is defended once, by your queen on d1"),
        ("the pawn on d4 is not defended", r"^No: your pawn on d4 is defended by your queen on d1"),
        ("Bishop on C blocked.", r"bishop on c1 (?:is not shut in|loses the way to \w\d, but it can still go to)"),  # (real)
    ]),
    (SCAN, "my move is knight on b1 to c3", [
        ("But that pawn is defended twice.", r"^No: your pawn on d\d is defended once, by your "),  # (real): "that pawn" is the one just talked about
        ("the pawn on d5 is defended once", r"^You're right: your pawn on d5 is defended once, by your pawn on c4"),
        ("why", r"Knight"),
        ("why not pawn takes c6", r"(?i)pawn takes c6"),
        ("that pawn is free", r"^No: the pawn on c6 is defended by the pawn on b7 and the knight on b8"),
        ("the knight on f6 defends the pawn", r"knight on f6 defends the pawn"),
    ]),
    (ITAL, "my move is knight on f3 takes e5", [
        ("Why?", r"knight on e5 has no defender: they play knight takes back on e5, you reply .* down"),  # (real)
        ("but the pawn on e5 is not defended", r"^No: the pawn on e5 is defended by the knight on c6"),
        ("the pawn on e5 is defended", r"^You're right: the pawn on e5 is defended once, by the knight on c6"),
        ("why not castle king side", r"(?i)castle king side"),
        ("no, that's wrong", r"^I checked the board again\. "),
        ("why not knight to h4", r"^No\. Your knight on h4 has no defender: they play queen takes h4"),
        ("is my knight on e5 attacked? why", r"^You're right: the knight on c6 attacks your knight on e5"),
    ]),
    (OPEN, "my move is queen to h5", [
        ("why", r"(?i)queen to h5"),
        ("why not knight to f3", r"(?i)^you're right: knight to f3"),
        ("they can take my queen", r"^No: nothing attacks your queen on h5"),
        ("the pawn on e5 is defended", r"^No: nothing defends the pawn on e5"),
        ("that's already defended", r"^No: nothing defends the pawn on e5"),
        ("why not pawn to e6", r"^I can't see the latest board\.$"),
        ("what about bishop to a3", r"^I can't see the latest board\.$"),
        ("my queen is safe", r"^No: nothing defends your queen on h5"),
    ]),
    (OPEN, "my move is bishop to a6", [
        ("why", r"bishop on a6 has no defender: they play (?:pawn|knight) takes a6, you reply .* down"),
        ("the bishop is hanging", r"^You're right: nothing defends your bishop on a6"),
        ("the knight on b8 can take my bishop", r"^You're right: the pawn on b7 and the knight on b8 attack your bishop on a6"),
        ("why is it a blunder", r"bishop on a6"),
    ]),
    (ITAL, "my move is pawn to c3", [
        ("why is that good", r"Pawn to c3"),
        ("why not bishop takes f7", r"(?i)bishop on f7 has no defender: they play king takes back on f7"),
        ("the bishop on c4 is stuck", r"^No: .*bishop on c4 is not shut in"),
    ]),
]


def spar(moves):
    return spar_title(moves)


@unittest.skipUnless(STOCKFISH, "no Stockfish here")
class Why(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach._forget)
        self.addCleanup(names.forget_question)
        self.moves = ""
        for patch in (mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH), mock.patch.object(sight, "foreground_title", lambda: TITLE),
                      mock.patch.object(chesscoach, "page", lambda fresh=False: (spar(self.moves), ""))):
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, words):
        return checkpoint.local(localcmd.try_local(words))

    def test_thirty_questions(self):
        self.assertGreaterEqual(sum(len(q) for _, _, q in QUESTIONS), 30)
        for moves, mine, questions in QUESTIONS:
            self.moves = moves
            chesscoach._forget()
            chesscoach.step()  # the background has seen the position, as it has in a game
            self.say(mine)
            for said, want in questions:
                with self.subTest(said=said, after=mine):
                    answer = self.say(said)
                    self.assertRegex(answer, want)
                    self.assertNotIn("sorry", answer.lower())
                    self.assertLessEqual(answer.count(". "), 2, answer)

    def test_why_over_a_second_says_checking(self):
        heard = []
        self.moves = OPEN
        self.say("my move is queen to h5")
        real = chesscoach.settle
        with mock.patch.object(chesscoach, "notify", heard.append), mock.patch.object(chesscoach, "CHECKING", 0.05), \
                mock.patch.object(chesscoach, "settle", lambda board: (time.sleep(0.2), real(board))):
            self.say("why")
        self.assertEqual(heard, ["Checking."])


class Stable(unittest.TestCase):
    """A best move is named only once it has stopped changing."""

    def setUp(self):
        self.addCleanup(chesscoach._forget)
        self.board = chess.Board()
        self.e4, self.d4, self.a3 = (chess.Move.from_uci(u) for u in ("e2e4", "d2d4", "a2a3"))

    def entry(self, best, settled):
        cp = chess.engine.Cp
        chesscoach._cache[self.board.fen()] = {"lines": [(best, cp(80), [best])], "moves": {self.a3.uci(): (cp(-60), [self.a3], cp(80))},
                                               "deep": settled, "settled": settled, "sure": {self.a3.uci()} if settled else set()}

    def test_settled_needs_depth_and_the_same_move(self):
        self.assertFalse(chesscoach.stable({d: self.e4 for d in range(1, 10)}))
        self.assertFalse(chesscoach.stable({**{d: self.e4 for d in range(1, 16)}, 16: self.d4}))
        self.assertTrue(chesscoach.stable({d: self.e4 for d in range(1, 17)}))

    def test_unsettled_names_no_best_move_then_says_when_it_changed(self):
        # _look_deeper off: this is the answer given before the deeper look has happened
        with mock.patch.object(chesscoach, "_count", lambda *_: None), mock.patch.object(chesscoach, "_look_deeper", lambda *_: None):
            self.entry(self.e4, False)
            said = str(chesscoach.judge(self.board, self.a3))
            self.assertNotIn("e4", said)
            self.assertNotIn("still checking", said)
            self.entry(self.e4, True)
            said = str(chesscoach.judge(self.board, self.a3))
            self.assertEqual(chesscoach._last["named"], self.e4)
            self.entry(self.d4, True)  # the longer look disagrees
            self.assertIn("I looked deeper: pawn to d4 is better than pawn to e4, because it", chesscoach.looked_deeper())
            self.assertEqual(chesscoach.looked_deeper(), "")  # said once


class Words(unittest.TestCase):
    def test_what_is_a_claim(self):
        for said, kind in (("that's not defended", "undefended"), ("it is already defended", "defended"), ("my bishop is stuck", "blocked"),
                           ("they can take my rook", "attacked"), ("d3 is better", "better"), ("why", "")):
            self.assertEqual(chesswhy.claim(said), kind, said)

    def test_why_about_something_else_is_not_the_coachs(self):
        with mock.patch.dict(chesscoach._last, {"at": time.monotonic(), "board": chess.Board()}):
            self.assertFalse(chesscoach._asks_why("why is the sky blue"))
            for said in ("why", "Why, though?", "why is it brilliant", "why not e4", "but why is that"):
                self.assertTrue(chesscoach._asks_why(said), said)

    def test_the_knight_you_take_is_not_the_piece_you_move(self):
        self.assertFalse(chesscoach.said_knight("pawn on b2 takes knight on c3"))
        self.assertTrue(chesscoach.said_knight("knight takes knight on c3"))


if __name__ == "__main__":
    unittest.main()
