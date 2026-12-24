"""Where the coach may help (never against a person or a BOT), what it reads from each kind of page, and the background work.
The pages in tests/chess_pages were written by hand after the sites' layout, not saved from the real sites."""
import shutil
import unittest
from pathlib import Path
from unittest import mock

import chess

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import chesscoach, chesspage, features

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

    def test_spar_set_position(self):
        head = "Spar\nStockfish 10:00\nAbandon and start the next game Replay this position Resign\n"
        fen = "4k3/8/8/8/8/8/4P3/4K3 b - - 0 41"
        found = chesspage.read("", head + f"Start position: {fen}\n41... Kd7 42. e4 Kd6\nPlan")
        self.assertEqual((found.sans, found.board.fullmove_number), (["Kd7", "e4", "Kd6"], 43))
        self.assertEqual(chesspage.read("", head + f"Start position: {fen}\n").board.fen(), fen)
        with self.assertRaises(chesspage.Unclear):
            chesspage.read("", head + "41... Kd7 42. e4 Kd6")


class Gate(unittest.TestCase):
    """Through the coach itself: a refused page never gets Stockfish, and nothing about moves is said."""

    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach._forget)
        self.shown = saved("lichess_computer_white")
        title = mock.patch.object(chesscoach.sight, "foreground_title", lambda: self.shown[0])
        title.start()
        self.addCleanup(title.stop)
        for name, fake in (("page", lambda fresh=False: self.shown), ("front", lambda: (1, self.shown[0]))):
            patch = mock.patch.object(chesscoach, name, fake)
            patch.start()
            self.addCleanup(patch.stop)

    def test_no_engine_against_a_person_or_a_bot(self):
        with mock.patch.object(chesscoach, "engine", side_effect=AssertionError("Stockfish was started")):
            for name, want in (("lichess_person", chesspage.PERSON), ("lichess_bot", chesspage.BOT)):
                self.shown = saved(name)
                self.assertFalse(chesscoach.step())
                for words in ("my move is d4", "hint", "coach me", "what's the best move"):
                    self.assertEqual(chesscoach.try_local(words, words).say, want, words)

    @unittest.skipUnless(STOCKFISH, "no Stockfish here")
    def test_ready_in_advance_silent_and_thrown_away(self):
        with mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH):
            said = []
            with mock.patch("builtins.print", lambda *a, **k: said.append(a)):
                while chesscoach.step():
                    pass
            self.assertEqual(said, [])  # nothing shown or said before you ask
            board = chesspage.read(*self.shown).board
            self.assertGreaterEqual(len(chesscoach._cache[board.fen()]["moves"]), chesscoach.LIKELY - 3)
            with mock.patch.object(chesscoach, "analyse", side_effect=AssertionError("searched again")), \
                    mock.patch.object(chesscoach, "analyse_move", side_effect=AssertionError("searched again")):
                self.assertTrue(chesscoach.try_local("my move is castle", "my move is castle").own_voice)
            old = board.fen()
            self.shown = saved("lichess_analysis")
            chesscoach.step()
            self.assertNotIn(old, chesscoach._cache)
            self.shown = saved("lichess_person")  # you go to a game against a person: Stockfish ends at once
            chesscoach.step()
            self.assertIsNone(chesscoach._engine["it"])
            self.assertEqual(chesscoach._cache, {})

    @unittest.skipUnless(STOCKFISH, "no Stockfish here")
    def test_the_move_you_already_played_and_leaving_the_page(self):
        with mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH):
            reply = chesscoach.try_local("my move is bishop c4", "my move is bishop c4")  # the computer has already replied
            self.assertNotIn("cannot find", reply)
            self.shown = ("Inbox - Gmail - Google Chrome", "")
            chesscoach.step()
            self.assertIsNone(chesscoach._engine["it"])

    def test_the_coach_owns_chess_words_only_while_on(self):
        self.assertTrue(chesscoach.owns("Jarvis, my move is knight f3 because it develops."))
        self.assertTrue(chesscoach.owns("What's the best move?"))
        self.assertFalse(chesscoach.owns("why is the sky blue"))
        self.assertFalse(chesscoach.owns("why"))  # no verdict just given
        features.set_on("chess", False)
        self.assertFalse(chesscoach.owns("my move is d4"))


if __name__ == "__main__":
    unittest.main()
