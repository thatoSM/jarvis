"""25 December: the board stayed at move 11 while he castled and played Rab1 and Rfd1, and "rook f1 to d1" was judged as
the a1 rook. The moves are the real game saved by the Spar page. No verdict without a proven current board."""
import contextlib
import io
import re
import shutil
import unittest
from unittest import mock

import chess

import test_commands  # noqa: F401  (installs the offline fakes)

from spar_title import spar_title
from jarvis import chesscoach, chesspage, features, names, sight

STOCKFISH = shutil.which("stockfish") or shutil.which("/usr/games/stockfish")
TITLE = "Opening repertoire drill - Google Chrome"
# game 10, 25 December (08:24 to 10:17)
GAME = ("d4 Nf6 c4 g6 Nc3 d5 cxd5 Nxd5 e4 Nxc3 bxc3 Bg7 Be3 c5 Be2 Qa5 Qd2 Bd7 Nf3 O-O O-O e6 Rab1 b6 Rfd1 Ba4 Rdc1 Nd7 h3 Rfd8").split()
OLD = chess.Board("rn3rk1/pp1bppbp/6p1/q1p5/3PP3/2P1BN2/P2QBPPP/R3K2R w KQ - 6 11")  # where the coach stayed stuck
PAGE_TEXT = "Spar\nAbandon and start the next game Rematch this line Resign\n1. " + " ".join(GAME[:2]) + " Plan"


def board_after(plies):
    board = chess.Board()
    for san in GAME[:plies]:
        board.push_san(san)
    return board


class Words(unittest.TestCase):
    """Every square and file you name must fit."""

    def sans(self, said, board):
        return [board.san(m) for m in chesscoach.parse_move(said, board)]

    def test_the_real_old_board_gives_no_verdict_for_rook_f1_to_d1(self):
        self.assertEqual(board_after(20).fen(), OLD.fen())
        for said in ("Rook f1 to d1", "rook f to d1", "the f rook to d1", "rook from f1 to d1", "Rfd1", "f1 to d1", "rook f1 d1"):
            self.assertEqual(self.sans(said, OLD), [], said)
        self.assertEqual(self.sans("rook a to d1", OLD), ["Rd1"])
        self.assertEqual(self.sans("a rook to d1", OLD), ["Rd1"])  # "a rook" is not the a file

    def test_on_the_right_board_it_is_the_f_rook(self):
        board = board_after(24)
        move = chesscoach.parse_move("Rook f1 to d1", board)
        self.assertEqual([m.uci() for m in move], ["f1d1"])

    def test_a_named_square_or_file_is_never_dropped(self):
        start = chess.Board()
        for said in ("g1 to f4", "knight b to f3", "knight on b1 to f3", "d takes e4", "c2 to e4", "nxd4", "takes e4", "the c pawn to e4", "bishop c3"):
            self.assertEqual(self.sans(said, start), [], said)
        self.assertEqual(self.sans("g1 to f3", start), ["Nf3"])  # not the f pawn to f3
        self.assertEqual(self.sans("e2 to e4", start), ["e4"])
        promote = chess.Board("8/6P1/8/8/8/8/k7/4K3 w - - 0 1")
        self.assertEqual(self.sans("h pawn to g8 making a knight", promote), [])


class Title(unittest.TestCase):
    def read(self, title):
        return chesspage.read(title, PAGE_TEXT)  # the page's text is there and must never be used

    def test_the_board_is_the_title_at_every_ply(self):
        for plies in range(len(GAME) + 1):
            found = self.read(spar_title(GAME[:plies]))
            self.assertEqual((found.board.fen(), found.ply, found.source), (board_after(plies).fen(), plies, "tab title"))
            self.assertEqual(len(found.board.move_stack), min(plies, 2))

    def test_edge_adds_to_the_title(self):
        title = spar_title(GAME[:5], browser=" and 2 more pages - Personal - Microsoft\u200b Edge")
        self.assertEqual(self.read(title).ply, 5)

    def test_nothing_else_gives_a_board(self):
        good = spar_title(GAME[:24], browser="")
        bad = [TITLE, "", "Spar", good[:-5], good[:80], good.replace("ply=24", "ply=1"), good.replace("last=b6", "last=Ba4"),
               good.replace("fen=", "fen=x"), good.replace(board_after(24).fen(), board_after(22).fen()),  # an old position
               re.sub(r"moves=[^;]+", "moves=a1a8,h1h8", good), good.replace("state=play", "state=maybe")]
        for title in bad:
            with self.assertRaises(chesspage.NoBoard, msg=title) as caught:
                self.read(title)
            self.assertEqual(str(caught.exception), "I can't see the board.")

    def test_a_model_never_sees_the_board_in_the_title(self):
        self.assertEqual(chesspage.without_board(spar_title(GAME[:9])), "Opening repertoire drill - Google Chrome")


@unittest.skipUnless(STOCKFISH, "no Stockfish here")
class Coach(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach._forget)
        self.addCleanup(names.forget_question)
        self.title = spar_title(GAME[:24])
        for patch in (mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH), mock.patch.object(sight, "foreground_title", lambda: self.title),
                      mock.patch.object(chesscoach, "front", lambda: (1, self.title)), mock.patch.object(chesscoach, "REREADS", (0.0, 0.0))):
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, words):
        return chesscoach.try_local(words.lower().rstrip(".?"), words).say

    def test_every_verdict_is_logged_with_its_board(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.say("my move is rook f1 to d1")
        self.assertIn(f"[chess] verdict: fen={board_after(24).fen()} | ply=24 | source=tab title | move=Rfd1", out.getvalue())

    def test_old_boards_and_bad_titles_give_no_verdict(self):
        """He is at ply 24 and names Rfd1, or at ply 28 and names h3: boards where Rfd1 is not there, or broken titles, judge nothing. A real older board where the very move you name is
        also legal (ply 22 here) cannot be told apart by its content: only reading the live title rules that out."""
        offered = [(spar_title(GAME[:plies]), "my move is rook f1 to d1") for plies in (0, 8, 10, 18, 20)]
        offered += [(title, "my move is rook f1 to d1") for title in (TITLE, spar_title(GAME[:24])[:100])]
        with mock.patch.object(chesscoach, "judge", side_effect=AssertionError("a verdict on an old board")):
            for self.title, words in offered:
                for say in (lambda: self.say(words), lambda: chesscoach._run(lambda: chesscoach._either("rook f1 to d1", "rook d1", lambda: chesscoach.verdict("rook f1 to d1"), lambda: chesscoach.verdict("rook d1")))().say):
                    self.assertIn(say(), ("I can't see the board.", "I can't see the latest board."), self.title)


class Lichess(unittest.TestCase):
    def test_two_reads_must_agree(self):
        title = "Play Stockfish level 3 • lichess.org"
        texts = iter(["Stockfish level 3\n1. e4 e5", "Stockfish level 3\n1. e4 e5 2. Nf3 Nc6"])
        with mock.patch.object(chesscoach, "page", lambda fresh=False: (title, next(texts))), self.assertRaises(chesspage.NoBoard):
            chesscoach.read_page()
        same = "Stockfish level 3\n1. e4 e5"
        with mock.patch.object(chesscoach, "page", lambda fresh=False: (title, same)):
            self.assertEqual(chesscoach.read_page().ply, 2)


if __name__ == "__main__":
    unittest.main()
