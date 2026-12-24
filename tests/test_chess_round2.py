"""24 December, 20:16-20:47: the exact sentences from the log. The position is made up to fit them (the board was not logged)."""
import asyncio
import shutil
import time
import unittest
from unittest import mock

import chess
import chess.engine

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import ack, chesscoach, features, live, names, reader, sight

STOCKFISH = shutil.which("stockfish") or shutil.which("/usr/games/stockfish")
TITLE = "Opening repertoire drill - Google Chrome"
# white to move: Nxf6 is on, their queen looks at d4, Bd3 defends Ne4 and the c4 pawn and shuts the d-file behind d4
CENTRE = "1. c4 e6 2. Nc3 d5 3. d4 Nf6 4. e4 dxe4 5. Nxe4 h6"

AT_2019 = ("But their queen can take if I take the knight on F6. If I move the bishop to D3, I'm able to protect that knight "
           "while able to develop a piece, but then I will lose the pawn.")
AT_2020 = ("I meant bishop to D3 defends the knight, not the pawn. It defends the knight on C4 but leaves the pawn on D4 "
           "undefended and their queen can take it.")
AT_2046 = "My move is A8 and promote to a queen."


def spar(moves):
    return "Spar\nStockfish 10:00\nYou 10:00\nAbandon and start the next game Rematch this line Resign\n" + moves + "\nPlan: castle early"


@unittest.skipUnless(STOCKFISH, "no Stockfish here")
class Coach(unittest.TestCase):
    def setUp(self):
        features.set_on("chess", True)
        self.addCleanup(features.set_on, "chess", False)
        self.addCleanup(chesscoach._forget)
        self.addCleanup(names.forget_question)
        self.moves = CENTRE
        for patch in (mock.patch.object(chesscoach, "engine_path", lambda: STOCKFISH), mock.patch.object(sight, "foreground_title", lambda: TITLE),
                      mock.patch.object(chesscoach, "page", lambda fresh=False: (TITLE, spar(self.moves)))):
            patch.start()
            self.addCleanup(patch.stop)

    def say(self, words):
        return chesscoach.try_local(words.lower().rstrip(".?"), words).say


class SeveralClaims(Coach):
    def setUp(self):
        super().setUp()
        self.say("my move is bishop to d3")

    def test_2019_the_threat_is_answered_first(self):
        said = self.say(AT_2019)
        self.assertTrue(said.startswith("Yes, you can lose your pawn on d4: their queen can take it, and nothing defends it."), said)
        self.assertIn("Yes: after knight takes f6, their queen can take back on f6.", said)
        self.assertIn("bishop to d3 defends your knight on e4", said)

    def test_2020_undefended_belongs_to_the_pawn_and_the_wrong_square_is_asked(self):
        said = self.say(AT_2020)
        self.assertTrue(said.startswith("Yes: their queen can take your pawn on d4, and nothing defends it."), said)
        self.assertIn("There is no knight on c4.", said)
        self.assertIn("e4", said)
        self.assertNotIn("queen on d8", said)


class Promotion(unittest.TestCase):
    BOARD = "8/P3k3/8/8/8/8/8/4K2R w - - 0 1"

    def test_2046_the_piece_after_promote_is_not_the_mover(self):
        board = chess.Board(self.BOARD)
        for words, expected in (("A8 and promote to a queen", "a7a8q"), ("a8 and make a queen", "a7a8q"), ("a8 and promote to a knight", "a7a8n")):
            self.assertEqual([m.uci() for m in chesscoach.parse_move(words, board)], [expected], words)
        match = chesscoach.MY_MOVE.search(AT_2046)
        self.assertEqual([m.uci() for m in chesscoach.parse_move(match[1], board)], ["a7a8q"])
        self.assertFalse(chesscoach.said_knight("a8 and promote to a knight"))


class Wording(Coach):
    """20:42:34 "Knight to c4 is good. ... It costs about 2.5 pawns." """

    def text(self, mine, best):
        board = chess.Board("4k3/8/8/8/8/8/3PPPPP/1N2K2R w K - 0 1")
        move, top = chess.Move.from_uci("b1c3"), chess.Move.from_uci("h2h4")
        score, best_score = (chess.engine.Cp(v) for v in (mine, best))
        with mock.patch.object(chesscoach, "score_for", lambda b, m: (score, [move], best_score)), \
                mock.patch.object(chesscoach, "lines_for", lambda b: [(top, best_score, [top])]), \
                mock.patch.object(chesscoach, "label", lambda *a: "good"), mock.patch.object(chesscoach, "_count", lambda *a: None):
            return chesscoach._verdict_text(board, move)[0]

    def test_far_ahead_says_still_winning_and_never_good(self):
        said = self.text(900, 1150)
        self.assertTrue(said.startswith("Still winning. Knight to c3."), said)
        self.assertNotIn("good", said.lower())

    def test_not_ahead_is_an_inaccuracy(self):
        self.assertTrue(self.text(-500, -250).startswith("Inaccuracy. "))

    def test_a_small_cost_is_still_good(self):
        self.assertTrue(self.text(20, 70).startswith("Good. "))


class FinalVerdict(Coach):
    def unsettled(self):
        real = chesscoach.analyse
        said = []
        first = mock.patch.object(chesscoach, "analyse", lambda b, s=None, stop=None: (real(b, s, stop)[0], stop is not None))
        first.start()
        self.addCleanup(first.stop)
        notify = mock.patch.object(chesscoach, "notify", said.append)
        notify.start()
        self.addCleanup(notify.stop)
        return said

    def wait(self):
        for thread in __import__("threading").enumerate():
            if thread.name == "chess-final":
                thread.join(10)

    def test_it_is_said_by_itself(self):
        said = self.unsettled()
        self.assertIn("still checking", self.say("my move is bishop to d3"))
        self.wait()
        self.assertEqual(len(said), 1)
        self.assertNotIn("still checking", said[0])
        self.assertTrue(ack.split_verdict(said[0])[0], said[0])

    def test_not_after_you_have_moved_on(self):
        said = self.unsettled()
        with chesscoach._lock:  # held: the final look cannot finish before your next sentence
            self.say("my move is bishop to d3")
            chesscoach._moved_on()
        self.wait()
        self.assertEqual(said, [])

    def test_not_when_the_game_went_on(self):
        board = chesscoach.read_page().board
        self.moves = CENTRE + " 6. Bd3 Be7 7. Nf3"
        self.assertFalse(chesscoach._still_here(board, chess.Move.from_uci("f1d3")))


class FakeReader:
    """Reads a part 0.3 s after it is asked for, the way the real one holds a line until it has been checked."""
    marks = {}

    def __init__(self, log):
        self.log = log

    async def read(self, line, play, say=print):
        await asyncio.sleep(0.3)
        self.log.append(("read", line))
        play(b"\1\0" * 100)


class Voice(unittest.TestCase):
    def run_line(self, line, clips, fail=False):
        log, said = [], []
        session = live.LiveSession.__new__(live.LiveSession)
        player = mock.Mock(busy=lambda: False, write=lambda data: log.append(("play", len(data))))
        convo = mock.Mock(lines=0, tools_active=0, turn_done=True)
        session.clock, session.captions, session._player, session._turn = time.monotonic, None, player, None
        session._said, session._reading, session.verdict_clips = [], False, clips
        session._reader = FakeReader(log)
        if fail:
            async def read(*a):
                raise reader.NotSaid("down")
            session._reader.read = read

        async def go():
            session._line_lock = asyncio.Lock()
            session.say_local = lambda text: log.append(("SECOND VOICE", text))
            with mock.patch.object(live.connectivity, "reachable", lambda: False):
                await session._line(convo, line, said.append, verdict=True)
        asyncio.run(go())
        return log, said

    def test_the_verdict_word_plays_first_then_the_details_sentence_by_sentence(self):
        log, said = self.run_line("Mistake. Rook to d1. Best is pawn to b4.", {"Mistake": b"\0\0" * 1000})
        self.assertEqual(log[0], ("play", 2000))
        self.assertEqual([x for kind, x in log if kind == "read"], ["Rook to d1.", "Best is pawn to b4."])
        self.assertTrue(any("[voice] 'Mistake' clip" in s for s in said))
        self.assertTrue(any("part 2/2" in s for s in said))

    def test_never_a_second_voice(self):
        for clips in ({}, {"Best": b"\0\0" * 1000}):
            log, _ = self.run_line("Best: pawn to c4 is the move.", clips, fail=True)
            self.assertNotIn("SECOND VOICE", [kind for kind, _ in log])


if __name__ == "__main__":
    unittest.main()
