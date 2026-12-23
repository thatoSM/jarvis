"""A video or a search about chess is not a board: it must not pause sight or make clicks go blind (log 23 Dec 20:24:44)."""
import unittest

from jarvis import chesspage, sight


class ChessTitle(unittest.TestCase):
    def test_videos_and_searches_are_not_chess(self):
        for title in ("Chess Club Showdown - YouTube", "Chess Club Showdown - YouTube - Google Chrome", "Stockfish vs Magnus - YouTube - Microsoft Edge",
                      "lichess tutorial - Google Search - Google Chrome", "chess.com - Search - Personal - Microsoft Edge"):
            self.assertFalse(chesspage.chess_title(title), title)
            self.assertEqual(chesspage.input_refusal(title), "", title)
            self.assertFalse(sight.is_sensitive(title), title)

    def test_real_boards_still_are(self):
        for title in ("Play Stockfish level 3 • lichess.org - Google Chrome", "Play Chess Online vs Computer - Chess.com - Google Chrome",
                      "Opening repertoire drill - Google Chrome", "Stockfish 19"):
            self.assertTrue(chesspage.chess_title(title), title)


if __name__ == "__main__":
    unittest.main()
