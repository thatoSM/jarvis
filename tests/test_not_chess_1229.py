"""29 December 16:03: "What do you think about this matchup on my screen?" with a video game in front went to Stockfish."""
import json
import unittest
from unittest import mock

from jarvis import confirm, games, intent, result as res, screenread, sight
from jarvis.tools import chess_tool

LOL = "League of Legends (TM) Client"
MATCHUP = "What do you think about this matchup on my screen?"


class NotChess(unittest.TestCase):
    def ask(self, words, title=LOL, game=True, seen="", move=""):
        confirm.begin_turn(words)
        self.pictures = []

        def model(images, prompt):
            self.pictures.append(1)
            return json.dumps({"placement": seen, "turn": "w"})
        with mock.patch.object(intent, "heard", return_value=words), mock.patch.object(chess_tool, "_front", return_value=(1, title)), \
                mock.patch.object(games, "in_front", return_value=game), mock.patch.object(sight, "picture_block", return_value=""), \
                mock.patch.object(chess_tool, "_picture", return_value=b""), mock.patch.object(screenread, "_model_call", model), \
                mock.patch.object(chess_tool.engine, "facts", return_value=("Best is e4.", "e4")):
            return res.of(chess_tool.stockfish(move))

    def test_a_matchup_in_a_game_is_not_read_at_all(self):
        done = self.ask(MATCHUP)
        self.assertEqual((done.status, done.say, self.pictures), (res.FAILED, "I see no chess board there.", []))
        self.assertIn("call pc_look", done)
        self.assertIn("not a chess question", done)

    def test_a_good_move_with_no_board_is_handed_on(self):
        for seen in ("", "not a chess board", "8/8"):
            done = self.ask("Was that a good move?", title="Videos - Player", game=False, seen=seen)
            self.assertEqual(done.say, "I see no chess board there.", seen)
            self.assertIn("call pc_look", done)

    def test_a_board_really_in_front_still_works(self):
        done = self.ask("What's the best move?", title="My board app", game=False, seen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR")
        self.assertEqual(done.status, res.OK)
        self.assertEqual(self.pictures, [1])

    def test_naming_chess_reads_the_screen_anywhere(self):
        done = self.ask("Who is winning this chess game?", seen="rnbqkbnr/pppppppp/8/8/8/8/PPPPPPPP/RNBQKBNR")
        self.assertEqual(done.status, res.OK)


if __name__ == "__main__":
    unittest.main()
