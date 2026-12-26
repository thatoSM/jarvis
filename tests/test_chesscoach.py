"""The chess tool: any wording becomes one legal move or a question, the page becomes the board, and every judgement is
Stockfish's. The positions are from the owner's real games in the log."""
import contextlib
import io
import json
import random
import shutil
import unittest
from unittest import mock

import chess
import chess.engine

import test_commands  # noqa: F401  (installs the offline fakes)

from spar_title import spar_title
from jarvis import checkpoint, chess_setup, chesscoach, chesspage, config, features, localcmd, request, screenread, sight
from jarvis import result as res
from jarvis.tools import ALL_TOOLS
from jarvis.tools.chess_tool import chess_coach

STOCKFISH = shutil.which("stockfish") or shutil.which("/usr/games/stockfish")
TITLE = "Opening repertoire drill - Google Chrome"
LICHESS = "Play Stockfish level 3 • lichess.org - Google Chrome"
OLD = "1. d4 Nf6 2. c4 g6 3. Nc3 d5 4. cxd5 Nxd5"
NOW = OLD + " 5. e4 Nxc3"


def after(*sans, start=None):
    board = chess.Board(start) if start else chess.Board()
    for san in sans:
        board.push_san(san)
    return board


def sans(said, board):
    return [board.san(m) for m in chesscoach.find_moves(said, board)]


ENDING = after("e3", "Kd3", start="8/8/p6r/8/2K1pk2/8/2P5/6R1 b - - 4 43")  # 25 December, 19:37


class Words(unittest.TestCase):
    def test_a_square_is_the_piece_that_can_go_there(self):
        for said in ("H2", "h2", "rook to h2", "Rh2", "the rook goes to h two", "R h2"):
            self.assertEqual(sans(said, ENDING), ["Rh2"], said)  # the pawn he does not have was judged that evening
        self.assertEqual(sans("E6", ENDING), ["Re6"])
        self.assertEqual(sans("e2", ENDING), ["e2"])  # a pawn when a pawn can
        self.assertEqual(sans("King F3", ENDING), ["Kf3"])

    def test_spoken_and_written_moves(self):
        board = after("e4", "e5", "Bc4", "Nc6", "Qh5", "Nf6")
        for said in ("queen takes f7 because it is mate", "Qxf7", "Qxf7#", "queen captures on f 7", "queen to f7"):
            self.assertEqual(sans(said, board), ["Qxf7#"], said)
        for said in ("night c3", "knight to see three", "n c3", "Nc3", "knight from b1 to c3"):
            self.assertEqual(sans(said, board), ["Nc3"], said)
        castled = after("e4", "e5", "Nf3", "Nc6", "Bc4", "Bc5")
        for said in ("castle king side", "O-O", "0-0", "castling short"):
            self.assertEqual(sans(said, castled), ["O-O"], said)
        self.assertEqual(sans("queen side pawn to see four", after("d4", "d5")), ["c4"])

    def test_every_legal_move_said_in_any_way_is_that_move(self):
        """Generated, not from a log: 40 random positions, every legal move, five ways to say it."""
        rng = random.Random(7)
        for _ in range(40):
            board = chess.Board()
            for _ in range(rng.randrange(60)):
                if board.is_game_over():
                    break
                board.push(rng.choice(list(board.legal_moves)))
            for move in board.legal_moves:
                piece, start, to = chess.piece_name(board.piece_type_at(move.from_square)), chess.square_name(move.from_square), chess.square_name(move.to_square)
                ways = [board.san(move), board.san(move).lower() if piece in ("knight", "pawn") else board.san(move)]
                if not board.is_castling(move):
                    verb = "takes" if board.is_capture(move) else "to"
                    end = f" and promote to a {chess.piece_name(move.promotion)}" if move.promotion else ""
                    ways += [f"{piece} {start} {verb} {to}{end}", f"my {piece} on {start} {verb} {to}{end}", f"{start} {to}{end}"]
                for said in ways:
                    found = chesscoach.find_moves(said, board)
                    self.assertIn(move, found, (said, board.fen()))
                    self.assertTrue(len(found) == 1 or said == ways[1], (said, board.fen()))

    def test_what_does_not_fit_is_never_another_move(self):
        start = chess.Board()
        for said in ("n b3", "nb3", "knight to b3", "g1 to f4", "knight b to f3", "d takes e4", "c2 to e4", "nxd4", "bishop c3", "why", "knight", "h7"):
            self.assertEqual(sans(said, start), [], said)

    def test_two_pieces_to_one_square(self):
        board = chess.Board("4k3/8/8/8/8/8/8/R4RK1 w - - 0 1")
        self.assertEqual(len(sans("rook d1", board)), 2)
        self.assertEqual(sans("rook a d1", board), ["Rad1"])

    def test_promotion(self):
        board = chess.Board("8/P3k3/8/8/8/8/8/4K2R w - - 0 1")
        self.assertEqual(sans("A8 and promote to a queen", board), ["a8=Q"])
        self.assertEqual(sans("a8 and make a knight", board), ["a8=N"])
        self.assertEqual(sans("pawn to a8", board), ["a8=Q"])


@unittest.skipUnless(STOCKFISH, "no Stockfish here")
class Tool(unittest.TestCase):
    def setUp(self):
        self.addCleanup(chesscoach.close)
        self.addCleanup(chesscoach._forget)
        chesscoach._forget()
        self.board, self.fresh, self.reads = ENDING, None, []

        def read(fresh=False, quiet=False):
            self.reads.append(fresh)
            return chesspage.Position(self.fresh if fresh and self.fresh else self.board, [])
        for patch in (mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH), mock.patch.object(chesscoach, "read_page", read),
                      mock.patch.object(sight, "foreground_title", lambda: LICHESS), mock.patch.object(chesscoach, "REREADS", (0.0, 0.0))):
            patch.start()
            self.addCleanup(patch.stop)

    def ask(self, move=""):
        with contextlib.redirect_stdout(io.StringIO()):
            return chess_coach(move)

    def test_the_model_can_call_it_and_it_is_only_reading(self):
        self.assertIn(chess_coach, ALL_TOOLS)
        self.assertIn("chess_coach", request.READS)
        self.assertIn("call chess_coach", config.system_prompt())

    def test_h2_is_the_rook_and_stockfish_judges_it(self):
        said = self.ask("H2")
        self.assertEqual((said.status, said.checked), (res.OK, "Stockfish"))
        self.assertIn("Stockfish on rook to h2 by Black", str(said))
        self.assertIn("Black: king f4; rook h2", str(said))

    def test_a_bad_move_names_a_better_one_with_the_line(self):
        said = str(self.ask("king f3"))
        self.assertRegex(said, r"king to f3 by Black: (blunder|mistake)\.")
        self.assertRegex(said, r"Better is rook to \w\d.*worth \d+\.\d pawns more")

    def test_no_move_gives_the_position(self):
        self.assertRegex(str(self.ask()), r"Black to move, \+\d.*best move is rook to")

    def test_an_unclear_move_is_asked_and_never_judged(self):
        self.board = chess.Board("4k3/8/8/8/8/8/8/R4RK1 w - - 0 1")
        self.assertRegex(self.ask("rook d1").say, r"^Which one: rook to d1 from [af]1 or rook to d1 from [af]1\?$")
        for said in ("h7", "knight to c3", "blah"):
            reply = self.ask(said)
            self.assertEqual(reply.status, res.ASKED)
            self.assertIn("NOT JUDGED", str(reply))

    def test_a_move_the_board_does_not_know_yet_reads_the_page_again(self):
        self.board, self.fresh = after(*[w for w in OLD.split() if "." not in w]), after(*[w for w in NOW.split() if "." not in w])
        self.assertIn("pawn takes back on c3", str(self.ask("bxc3")))
        self.assertIn(True, self.reads)

    def test_the_move_you_have_just_played(self):
        self.board = after("e4", "e5", "Qh5", "Nc6")
        self.assertIn("queen to h5 by White", str(self.ask("queen h5")))

    def test_a_broken_engine_is_admitted(self):
        with mock.patch.object(chesscoach, "analyse", side_effect=RuntimeError("engine died")):
            reply = self.ask("h2")
        self.assertEqual((reply.status, reply.say), (res.FAILED, "Stockfish or the board failed, so I can't judge that."))

    def test_a_person_is_never_helped(self):
        with mock.patch.object(chesscoach, "read_page", side_effect=chesspage.Refused(chesspage.PERSON)):
            for move in ("", "h2"):
                reply = self.ask(move)
                self.assertEqual((reply.status, str(reply.say)), (res.REFUSED, chesspage.PERSON))
                self.assertIn(reply.reason, request.FINAL_REFUSALS)

    def test_the_answer_may_name_what_stockfish_said_and_nothing_else(self):
        self.assertIn(checkpoint.NO_CHESS, checkpoint.sentence(None, "Rook to h2 is a great move."))
        self.ask("h2")
        self.assertEqual(checkpoint.sentence(None, "Rook to h2 is fine."), "Rook to h2 is fine.")
        self.assertIn(checkpoint.NO_CHESS, checkpoint.sentence(None, "Your queen on b7 is hanging."))


class Labels(unittest.TestCase):
    """Fixed scores: at the limit, a short search differs from machine to machine."""

    def test_limits(self):
        cp = chess.engine.Cp
        lines = [(chess.Move.from_uci("e2e4"), cp(0), []), (chess.Move.from_uci("d2d4"), cp(0), [])]
        for score, word in ((-50, "good"), (-60, "inaccuracy"), (-115, "mistake"), (-170, "blunder")):
            self.assertEqual(chesscoach.label(chess.Board(), chess.Move.from_uci("a2a3"), lines, cp(score), []), word, score)

    def test_walking_past_a_mate_in_one_is_never_best(self):
        board = chess.Board("2r5/q4p1k/4pQ1P/6P1/8/4R1P1/8/5NK1 w - - 1 41")
        mate, move = chess.Move.from_uci("f6g7"), chess.Move.from_uci("g1g2")
        lines = [(mate, chess.engine.Mate(1), [mate]), (move, chess.engine.Cp(3500), [move])]
        self.assertEqual(chesscoach.label(board, move, lines, chess.engine.Cp(3500), [move]), "missed win")

    def test_an_exchange_is_no_sacrifice_and_a_piece_for_a_pawn_is(self):
        board = chess.Board("rnbqkb1r/ppp1pp1p/5np1/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq - 0 4")
        line = [chess.Move.from_uci(u) for u in ("c4d5", "f6d5", "e2e4", "d5c3", "b2c3")]
        for stop in (1, 4, 5):
            self.assertFalse(chesscoach.sacrifices(board, line[:stop]), line[:stop])
        board = chess.Board("r1bq1rk1/pppp1ppp/2n2n2/2b1p3/2B1P3/3P1N2/PPP2PPP/RNBQ1RK1 w - - 0 6")
        self.assertTrue(chesscoach.sacrifices(board, [chess.Move.from_uci(u) for u in ("c4f7", "f8f7")]))

    def test_settled_needs_depth_and_the_same_move(self):
        e4, d4 = chess.Move.from_uci("e2e4"), chess.Move.from_uci("d2d4")
        self.assertFalse(chesscoach.stable({d: e4 for d in range(1, 10)}))
        self.assertFalse(chesscoach.stable({**{d: e4 for d in range(1, 16)}, 16: d4}))
        self.assertTrue(chesscoach.stable({d: e4 for d in range(1, 17)}))


class PointsItOut(unittest.TestCase):
    """You play a brilliant move and say nothing: he tells you once, from what was already worked out."""

    def setUp(self):
        self.addCleanup(chesscoach._forget)
        chesscoach._forget()
        self.before = chess.Board("6k1/5pp1/7p/8/8/8/5PPP/3QR1K1 w - - 0 1")
        self.good, self.other = chess.Move.from_uci("d1d8"), chess.Move.from_uci("d1d2")

    def played(self, move, reply):
        after = self.before.copy()
        after.push(move)
        after.push(chess.Move.from_uci(reply))
        return after

    def test_once_and_only_when_it_was(self):
        cp = chess.engine.Cp
        chesscoach._cache[self.before.fen()] = {"lines": [(self.good, cp(300), [self.good]), (self.other, cp(20), [self.other])], "moves": {},
                                                "deep": True, "settled": True, "sure": {"d1d8", "d1d2"}}
        with mock.patch.object(chesscoach, "sacrifices", lambda board, line: line[0] == self.good):
            board = self.played(self.good, "g8h7")
            self.assertTrue(chesscoach.brilliant(board).startswith("Brilliant! Queen to d8, check"))
            self.assertEqual(chesscoach.brilliant(board), "")
            self.assertEqual(chesscoach.brilliant(self.played(self.other, "g8h7")), "")

    def test_a_position_he_never_looked_at_says_nothing(self):
        self.assertEqual(chesscoach.brilliant(self.played(self.good, "g8h7")), "")


class NoAdviceWithoutStockfish(unittest.TestCase):
    def setUp(self):
        self.addCleanup(chesscoach._forget)
        chesscoach._forget()

    def front(self, title):
        patch = mock.patch.object(sight, "foreground_title", lambda: title)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_model_never_judges_by_itself(self):
        self.front(LICHESS)
        for said in ("Stockfish likes that.", "Great move!", "Knight to f3 is what I would do.", "You could play Nf3 here."):
            self.assertIn(checkpoint.NO_CHESS, checkpoint.sentence(None, said), said)

    def test_ordinary_talk_is_left_alone(self):
        self.front("Inbox - Google Chrome")
        for said in ("The queen is visiting Paris.", "Good move, that job pays better.", "It is the best move you can make for your health."):
            self.assertEqual(checkpoint.sentence(None, said), said)

    def test_no_pictures_of_a_board(self):
        def ask(*_):
            raise AssertionError("a picture was taken")
        for title, want in (("Play someguy (1500) • lichess.org - Google Chrome", chesspage.PERSON),
                            (LICHESS, chesspage.CHESS_PICTURE), (TITLE, chesspage.CHESS_PICTURE)):
            reply = screenread.read_screen("what is on the screen", grab=ask, ask=ask, title=lambda: title)
            self.assertEqual(reply.say, want, title)
            self.assertTrue(sight.is_sensitive(title))

    def test_the_screen_list_hides_the_moves(self):
        fen = "4k3/8/8/8/8/8/4P3/4K3 w - - 0 41"
        out = chesspage.without_moves(f'(10,20) text "1. e4 e5 2. Nf3" (30,40) button "Resign" FEN {fen}')
        self.assertNotIn("Nf3", out)
        self.assertNotIn(fen, out)
        self.assertIn('button "Resign"', out)


class Switch(unittest.TestCase):
    def setUp(self):
        self.addCleanup(lambda: (config.DATA_DIR / "features.json").unlink(missing_ok=True))
        (config.DATA_DIR / "features.json").unlink(missing_ok=True)

    def test_on_by_default_and_can_be_turned_off(self):
        with mock.patch.object(chesscoach, "engine_path", lambda: "stockfish"):
            self.assertTrue(features.on("chess"))
            self.assertEqual(str(localcmd.try_local("turn the chess coach off")), "Chess coach is off.")
            self.assertEqual(chess_coach("e4").status, res.FAILED)
            self.assertEqual(str(localcmd.try_local("Jarvis, turn on chess coach")), "Chess coach is on.")

    def test_turning_it_on_without_stockfish_gives_the_command(self):
        with mock.patch.object(chesscoach, "engine_path", lambda: None):
            self.assertIn("run .\\run.ps1 -Mode chess-setup", localcmd.try_local("turn on chess coach").say)

    def test_no_sentence_is_taken_from_the_model(self):
        with mock.patch.object(sight, "foreground_title", lambda: LICHESS):
            for said in ("my move is knight f3", "why", "what's the best move", "is that good or brilliant", "hint"):
                self.assertIsNone(features.try_local(said, said), said)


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
