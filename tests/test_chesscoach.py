"""Chess coach: your words become one legal move, the Spar page's text becomes the board, and every judgement is Stockfish's."""
import json
import shutil
import unittest
from unittest import mock

import chess

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import checkpoint, chess_setup, chesscoach, config, features, localcmd, sight

PAGE = ("Spar\nYour mentor sets up every game\nStockfish 10:00\nYou 9:40\nStockfish played e5. Your move.\n"
        "Abandon and start the next game Rematch this line Resign\n1. e4 e5 2. Bc4 (book ends) Nc6 3. Qh5 Nf6 \nPlan: castle early")


def after(*sans):
    board = chess.Board()
    for san in sans:
        board.push_san(san)
    return board


class Words(unittest.TestCase):
    def one(self, said, board, want):
        moves = chesscoach.parse_move(said, board)
        self.assertEqual([board.san(m) for m in moves], [want], said)

    def test_spoken_and_written_moves(self):
        board = after("e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6")
        for said in ("queen takes f7 because it is mate", "Qxf7", "queen captures on f 7", "the queen takes eff" + " f7"):
            self.one(said, board, "Qxf7#")
        self.one("night c3", board, "Nc3")
        self.one("knight to see three", board, "Nc3")
        self.one("d3 to protect e4", board, "d3")
        self.assertEqual(chesscoach.parse_move("knight b6", board), [])
        castled = after("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5")
        self.one("I castle king side", castled, "O-O")

    def test_two_pieces_to_one_square(self):
        board = chess.Board("4k3/8/8/8/8/8/8/R4RK1 w - - 0 1")
        self.assertEqual(len(chesscoach.parse_move("rook d1", board)), 2)
        self.one("rook a d1", board, "Rad1")


class Page(unittest.TestCase):
    def test_move_list(self):
        board, sans = chesscoach.extract(PAGE)
        self.assertEqual(sans, ["e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6"])
        self.assertEqual(board.turn, chess.WHITE)

    def test_unclear_is_said_never_guessed(self):
        for text in ("a news page 1. e4 e5", PAGE.split("\n1. e4")[0], PAGE.replace("1. e4 e5 2. Bc4", "1. e4 e5 2. Bc7"),
                     PAGE.replace("1. e4 e5 2. Bc4 (book ends) Nc6 3. Qh5 Nf6", "23... Nf6 ")):
            with self.assertRaises(chesscoach.Unclear, msg=text):
                chesscoach.extract(text)


class Switch(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: (config.DATA_DIR / "features.json").unlink(missing_ok=True))
        (config.DATA_DIR / "features.json").unlink(missing_ok=True)

    def test_on_by_default_and_can_be_turned_off(self):
        patch = mock.patch.object(chesscoach, "engine_path", lambda: "stockfish")
        patch.start()
        self.addCleanup(patch.stop)
        self.assertTrue(features.on("chess"))
        localcmd.try_local("turn the chess coach off")
        for phrase in ("why", "hint", "why is the sky blue"):
            self.assertIsNone(features.try_local(phrase, phrase), phrase)
        self.assertEqual(str(localcmd.try_local("Jarvis, turn on chess coach")), "Chess coach is on.")
        self.assertTrue(features.on("chess"))
        self.assertEqual(str(localcmd.try_local("turn the chess coach off")), "Chess coach is off.")
        self.assertFalse(features.on("chess"))


@unittest.skipUnless(shutil.which("stockfish") or shutil.which("/usr/games/stockfish"), "no Stockfish here")
class Coach(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach.close)
        for patch in (mock.patch.object(chesscoach, "engine_path", lambda: shutil.which("stockfish") or "/usr/games/stockfish"),
                      mock.patch.object(sight, "foreground_title", lambda: "Opening repertoire drill - Google Chrome"),
                      mock.patch.object(chesscoach, "page", lambda fresh=False: ("Opening repertoire drill - Google Chrome", PAGE))):
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, words):
        return checkpoint.local(localcmd.try_local(words))

    def test_the_mate_and_a_blunder(self):
        right = self.say("My move is queen takes f7 because it is mate")
        self.assertEqual(chesscoach._last["mine"][0].uci(), "h5f7", right)
        wrong = self.say("I want to play queen takes e5 because it takes a pawn")
        self.assertEqual(chesscoach._last["named"].uci(), "h5f7", wrong)
        self.assertLessEqual(wrong.count(". ") + 1, 4, wrong)  # the verdict word is a sentence of its own
        why = self.say("why")
        self.assertLessEqual(why.count(". ") + 1, 2, why)
        self.assertNotIn("main line", why)
        self.assertIn("main line", self.say("show me the line"))

    def test_hints_go_one_step_at_a_time(self):
        self.assertIn("checks, captures and threats", self.say("hint"))
        self.assertIn("your queen", self.say("another hint"))
        self.assertIn("queen takes f7", self.say("hint"))

    def test_a_broken_engine_is_admitted(self):
        with mock.patch.object(chesscoach, "analyse", side_effect=RuntimeError("engine died")):
            self.assertIn("cannot judge", self.say("my move is d3"))


class Missing(unittest.TestCase):
    def test_turning_the_coach_on_without_stockfish_gives_the_command(self):
        self.addCleanup(features.set_on, "chess", False)
        with mock.patch.object(chesscoach, "engine_path", lambda: None):
            reply = localcmd.try_local("turn on chess coach")
        self.assertIn("run .\\run.ps1 -Mode chess-setup", reply.say)


class Download(unittest.TestCase):
    ASSETS = [{"name": f"stockfish-windows-x86-64{x}.zip", "size": 10, "browser_download_url": chess_setup.FROM + "v/x.zip"} for x in ("", "-avx2")]

    def test_picks_the_universal_build_of_stockfish_19(self):
        names = ("stockfish-windows-arm64-universal", "stockfish-windows-x86-64-universal", "stockfish-ubuntu-x86-64-universal")
        assets = [{"name": f"{n}.zip", "size": 10, "browser_download_url": chess_setup.FROM + f"sf_19/{n}.zip"} for n in names]
        self.assertEqual(chess_setup.pick(assets)["name"], "stockfish-windows-x86-64-universal.zip")

    def test_picks_avx2_and_asks_first(self):
        self.assertIn("avx2", chess_setup.pick(self.ASSETS)["name"])
        asked = []
        get = lambda url: asked.append(url) or json.dumps({"assets": self.ASSETS}).encode()
        self.assertEqual(chess_setup.main(ask=lambda q: "no", get=get, free=10 ** 11), 1)
        self.assertEqual(asked, [chess_setup.LATEST])
        self.assertEqual(chess_setup.main(ask=lambda q: self.fail("no room: do not even ask"), get=get, free=10 ** 9), 1)


if __name__ == "__main__":
    unittest.main()
