"""Step 1 (25 December): the coaching that was lost. The positions are the real ones from the 13:46 game in the log.

What already worked and has its test: board from the tab title only (test_chess_title.py), no help against people and "why?"
(test_chess_why.py, test_chesscoach.py), a new move cuts him off (test_chess_1225.py), the verdict word clip (test_chess_round2.py),
ties and "Develops a piece" (test_chess_real_use.py)."""
import unittest
from types import SimpleNamespace
from unittest import mock

import chess
import chess.engine

from jarvis import ack, captions, chesscoach, features

BG5 = "rnbqkb1r/pp2pppp/2p2n2/3p4/2PP4/2N5/PP2PPPP/R1BQKBNR w KQkq - 2 4"
A4 = "rn1qkb1r/pp2pppp/2p1bn2/6B1/2pP4/2N1PP2/PP4PP/R2QKBNR w KQkq - 1 7"


def held(jobs):
    """A stand-in for `threading` that keeps the follow-up job, so the test runs it when it likes."""
    return SimpleNamespace(Thread=lambda target, args, **_: SimpleNamespace(start=lambda: jobs.append((target, args))),
                           Timer=None)


@unittest.skipUnless(chesscoach.engine_path(), "needs Stockfish")
class Step1(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach._forget)
        for patch in (mock.patch.object(chesscoach, "_count", lambda *_: None), mock.patch.object(chesscoach, "notify", None)):
            patch.start()
            self.addCleanup(patch.stop)

    def judge(self, fen, san, said=""):
        board = chess.Board(fen)
        return chesscoach.judge(board, board.parse_san(san), said)

    def test_a_bad_move_gets_the_word_the_better_move_and_a_reason(self):
        said = self.judge(A4, "a4")
        self.assertRegex(str(said), r"^(Inaccuracy|Mistake)\. Better is [^.]+\. \w.+\.$")
        self.assertGreater(len(said.caption), len(str(said)))  # the fuller explanation is shown, not spoken

    def test_reasons_are_short_and_say_what_the_move_does_for_you(self):
        board = chess.Board(BG5)
        nf3, bg5 = board.parse_san("Nf3"), board.parse_san("Bg5")
        after = board.copy()
        after.push(bg5)
        line = [bg5, after.parse_san("dxc4")]
        self.assertEqual(chesscoach._about_better(board, bg5, nf3, [nf3], line, chess.engine.Cp(34)), "It saves your c4 pawn.")
        a4 = chess.Board(A4)
        self.assertEqual(chesscoach._gain(a4, a4.parse_san("e4")), "it takes the centre")

    def test_bg5_is_not_called_good(self):
        # the 4-second scores for that position (Nf3 +34, Bg5 -28). Fixed here: at the limit, a short search differs by machine
        board = chess.Board(BG5)
        lines = [(board.parse_san("Nf3"), chess.engine.Cp(34), []), (board.parse_san("e3"), chess.engine.Cp(33), [])]
        self.assertEqual(chesscoach.label(board, board.parse_san("Bg5"), lines, chess.engine.Cp(-28), []), "inaccuracy")

    def test_your_reason_is_answered(self):
        self.assertIn("Yes, it develops a piece.", str(self.judge(BG5, "Bg5", "bishop to g5 because it develops")))
        self.assertIn("No, it does not defend e4.", str(self.judge(A4, "a4", "a4 to protect e4")))

    def test_lichess_limits(self):
        lines = [(chess.Move.from_uci("e2e4"), chess.engine.Cp(0), []), (chess.Move.from_uci("d2d4"), chess.engine.Cp(0), [])]
        move = chess.Move.from_uci("a2a3")
        for cp, word in ((-50, "good"), (-60, "inaccuracy"), (-115, "mistake"), (-170, "blunder")):
            self.assertEqual(chesscoach.label(chess.Board(), move, lines, chess.engine.Cp(cp), []), word, cp)

    def test_the_better_move_follows_when_stockfish_has_not_settled(self):
        heard, self.later = [], []
        with mock.patch.object(chesscoach, "notify", heard.append), \
                mock.patch.object(chesscoach, "threading", held(self.later)):
            first = str(self.judge(A4, "a4"))
            self.assertNotIn("Better is", first)
            target, args = self.later[0]
            target(*args)
        self.assertIn("Better is ", str(heard[0]))

    def test_a_newer_move_drops_the_follow_up(self):
        heard, later = [], []
        with mock.patch.object(chesscoach, "notify", heard.append), \
                mock.patch.object(chesscoach, "threading", held(later)):
            self.judge(A4, "a4")
            chesscoach._moved_on()
            later[0][0](*later[0][1])
        self.assertEqual(heard, [])


class Captions(unittest.TestCase):
    def test_the_fuller_explanation_may_take_more_lines(self):
        model = captions.CaptionModel(max_lines=2, line_chars=20)
        model.set_reply("one two three four five. six seven eight nine ten. eleven twelve thirteen.", full=True)
        self.assertGreater(len(model.view().lines), 2)
        self.assertEqual(ack.split_verdict(ack.Line("Better is knight to f3."))[0], "")


if __name__ == "__main__":
    unittest.main()
