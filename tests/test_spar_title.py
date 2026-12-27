"""25 December: the board stayed at move 11 while he castled and played Rab1 and Rfd1, and "rook f1 to d1" was judged as
the a1 rook. The moves are the real game saved by the Spar page. No verdict without a proven current board."""
import re
import unittest

import chess

import test_commands  # noqa: F401  (installs the offline fakes)

from spar_title import spar_title
from jarvis import chesspage

TITLE = "Opening repertoire drill - Google Chrome"
# game 10, 25 December (08:24 to 10:17)
GAME = ("d4 Nf6 c4 g6 Nc3 d5 cxd5 Nxd5 e4 Nxc3 bxc3 Bg7 Be3 c5 Be2 Qa5 Qd2 Bd7 Nf3 O-O O-O e6 Rab1 b6 Rfd1 Ba4 Rdc1 Nd7 h3 Rfd8").split()
PAGE_TEXT = "Spar\nAbandon and start the next game Rematch this line Resign\n1. " + " ".join(GAME[:2]) + " Plan"


def board_after(plies):
    board = chess.Board()
    for san in GAME[:plies]:
        board.push_san(san)
    return board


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


if __name__ == "__main__":
    unittest.main()
