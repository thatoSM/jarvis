"""Where engine help is allowed (never against a person or a BOT), and what is read from each kind of page.
The pages in tests/chess_pages were written by hand after the sites' layout, not saved from the real sites."""
import shutil
import types
import unittest
from pathlib import Path
from unittest import mock

import chess

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import chesspage, config, sight, stockfish as engine, uia
from jarvis import result as res
from jarvis.tools import chess_tool

PAGES = Path(__file__).parent / "chess_pages"
STOCKFISH = shutil.which("stockfish") or shutil.which("/usr/games/stockfish")


def saved(name):
    title, text = (PAGES / f"{name}.txt").read_text(encoding="utf-8").split("\n", 1)
    return title, text


class Allowed(unittest.TestCase):
    def test_computer_as_white_and_black(self):
        found = chesspage.read(*saved("lichess_computer_white"))
        self.assertEqual((found.sans, found.board.turn, found.over), (["e4", "e5", "Nf3", "Nc6", "Bc4", "Nf6"], chess.WHITE, False))
        found = chesspage.read(*saved("lichess_computer_black"))
        self.assertEqual((found.sans[-1], found.board.turn), ("Nc3", chess.BLACK))

    def test_person_bot_and_unclear_are_refused_in_one_sentence(self):
        for name, want in (("lichess_person", chesspage.PERSON), ("lichess_bot", chesspage.BOT)):
            with self.assertRaises(chesspage.Refused) as caught:
                chesspage.read(*saved(name))
            self.assertEqual(str(caught.exception), want)
        for title in ("lichess.org • Free Online Chess - Google Chrome", "Chess: Play Chess Online - Chess.com - Google Chrome",
                      "Puzzles • lichess.org - Google Chrome", "Play Stockfish level 9 • lichess.org"):
            with self.assertRaises(chesspage.Refused, msg=title):
                chesspage.read(title, "1. e4 e5 Stockfish level 3")

    def test_a_computer_title_the_page_does_not_back_up_is_refused(self):
        title, text = saved("lichess_computer_white")
        with self.assertRaises(chesspage.Refused):
            chesspage.read(title, text.replace("Stockfish level 3", "somebody 1500"))

    def test_finished_and_loading(self):
        self.assertTrue(chesspage.read(*saved("lichess_finished")).over)
        with self.assertRaises(chesspage.Unclear) as caught:
            chesspage.read(*saved("lichess_loading"))
        self.assertIn("loading", str(caught.exception))

    def test_first_move_and_analysis_board(self):
        found = chesspage.read("Play Stockfish level 1 • lichess.org", "You play the white pieces\nIt's your turn!\nStockfish level 1")
        self.assertEqual((found.sans, found.board.fen()), ([], chess.STARTING_FEN))
        found = chesspage.read(*saved("lichess_analysis"))
        self.assertEqual(found.board.piece_at(chess.H5).symbol(), "Q")

    def test_chesscom_computer_and_browser_names(self):
        for end in (" - Google Chrome", " - Personal - Microsoft\u200b Edge", " and 3 more pages - Personal - Microsoft Edge", " - Brave", ""):
            title = "Play Chess Online Against the Computer - Chess.com" + end
            self.assertEqual(chesspage.kind(title), "chesscom-ai", title)
        self.assertEqual(chesspage.kind("Chess Analysis Board and PGN Editor - Chess.com - Google Chrome"), "chesscom-board")
        title = "Play Chess Online Against the Computer - Chess.com"
        self.assertEqual(chesspage.read(title, "Martin\n1.\ne4\ne5\n2.\nNf3\n0.4s\nNc6").sans, ["e4", "e5", "Nf3", "Nc6"])
        with self.assertRaises(chesspage.Refused):
            chesspage.read(title, "1. e4 e5\nOffer Draw")

    def test_chesscom_piece_icons_never_give_a_wrong_board(self):
        title = "Play Chess Online Against the Computer - Chess.com"
        for moves in ("1. e4 e5 2. f3", "1. e4 e5 2. f3 c6", "1. e4 e5 2. f3 c6 3. c4 f6", "1. e4 e5 2. Nf3 Nc6 3. xe5"):
            with self.assertRaises(chesspage.Unclear, msg=moves):
                chesspage.read(title, moves)
        self.assertEqual(chesspage.read(title, "1. e4 e5 2. d4").sans, ["e4", "e5", "d4"])

    def test_a_list_cut_short_is_refused_not_used(self):
        with self.assertRaises(chesspage.Unclear):
            chesspage.read("Play Stockfish level 3 • lichess.org", "Stockfish level 3\n1. e4 e5 2. Nf3 Nc6 3. Bb9 Nf6")


class Tool(unittest.TestCase):
    """Through the one chess tool: a game against a person never gets Stockfish."""

    def use(self, name, move=""):
        title, text = saved(name)
        with mock.patch.object(sight, "foreground_title", lambda: title), mock.patch.object(uia, "page_text", lambda handle: text), \
                mock.patch.object(chess_tool, "sys", types.SimpleNamespace(platform="win32")), mock.patch.object(chess_tool.winfocus, "front", lambda: 1):
            return chess_tool.stockfish(move)

    def test_no_engine_against_a_person_or_a_bot(self):
        with mock.patch.object(engine, "analyse", side_effect=AssertionError("Stockfish was started")):
            for name in ("lichess_person", "lichess_bot"):  # a title with a name in it: that page is not even read
                reply = self.use(name, "d4")
                self.assertEqual((reply.status, reply.say), (res.REFUSED, chesspage.PERSON))

    @unittest.skipUnless(STOCKFISH, "no Stockfish here")
    def test_the_board_on_a_computer_game_is_checked(self):
        with mock.patch.object(config, "CHESS_ENGINE", STOCKFISH):
            reply = self.use("lichess_computer_white", "O-O")
        self.assertEqual(reply.status, res.OK, str(reply))
        self.assertIn("O-O (king e1 to g1)", reply)


if __name__ == "__main__":
    unittest.main()
