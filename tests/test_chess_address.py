"""Chess help by the page's address: chess.com/play/computer is a computer game whatever words the page has."""
import contextlib
import io
import sys
import types
import unittest
from unittest import mock

from jarvis import chesspage, checkpoint, result as res, sight
from jarvis.tools import chess_tool

BOT_URL = "https://www.chess.com/play/computer"
TITLE = "Play Chess Online Against the Computer - Chess.com - Personal - Microsoft\u200b Edge"
PAGE = "Play Bots\nSend a message\nOffer Draw\n1. e4 e5 2. Nf3 Nc6\n"


class Address(unittest.TestCase):
    def test_the_address_proves_a_computer_game(self):
        self.assertEqual(chesspage.kind(TITLE, BOT_URL), "chesscom-ai")
        self.assertEqual(chesspage.read(TITLE, PAGE, BOT_URL).sans, ["e4", "e5", "Nf3", "Nc6"])
        self.assertEqual(chesspage.engine_refusal("Play Bots - Chess.com", url=BOT_URL), "")
        self.assertEqual(chesspage.engine_refusal("Chess.com - Play Chess Online", url=BOT_URL + "/some-bot"), "")

    def test_a_live_game_is_refused_whatever_the_title_says(self):
        for url in ("https://www.chess.com/game/live/123456", "https://www.chess.com/play/online", "https://www.chess.com/game/daily/9"):
            with self.assertRaises(chesspage.Refused):
                chesspage.read("Play - Chess.com", PAGE, url)
            self.assertEqual(chesspage.engine_refusal("Play - Chess.com", url=url), chesspage.PERSON)

    def test_disagreement_says_what_was_seen(self):
        for url in ("https://www.chess.com/game/live/123456", "https://www.chess.com/home"):
            with self.assertRaises(chesspage.Refused) as caught:
                chesspage.read(TITLE, PAGE, url)
            self.assertIn("The tab says computer, but the address is chess.com/", str(caught.exception))
            self.assertNotIn("against a person", str(caught.exception))
            self.assertNotIn("123456", str(caught.exception))

    def test_without_an_address_the_buttons_still_refuse(self):
        with self.assertRaises(chesspage.Refused) as caught:
            chesspage.read(TITLE, PAGE)
        self.assertIn("could not read its address", str(caught.exception))

    def test_lichess_bot_accounts_stay_refused(self):
        with self.assertRaises(chesspage.Refused) as caught:
            chesspage.read("Play somebot • lichess.org", "somebot\nBOT\n1. e4 e5", "https://lichess.org/abcdefgh")
        self.assertEqual(str(caught.exception), chesspage.BOT)

    def test_the_log_line_holds_no_user_name(self):
        line = chesspage.safe_seen("Play Zed_Quill99 (1500) • lichess.org", "https://lichess.org/@/Zed_Quill99")
        line += chesspage.safe_seen("Zed_Quill99 vs Other - Chess.com", "https://www.chess.com/member/zed_quill99")
        self.assertNotRegex(line.lower(), "zed|quill|other|1500|99")
        self.assertIn("chess.com/member/", line)

    def test_the_tool_helps_on_the_bot_page(self):
        uia = mock.Mock(**{"page_text.return_value": PAGE})
        out = io.StringIO()
        with mock.patch.object(chess_tool, "_front", return_value=(1, TITLE)), mock.patch.object(chess_tool, "uia", uia), \
                mock.patch.object(chess_tool.sys, "platform", "win32"), mock.patch.object(chesspage, "front_address", return_value=BOT_URL), \
                mock.patch.object(chess_tool.engine, "facts", return_value=("Best is Bb5.", "Bb5")), contextlib.redirect_stdout(out):
            self.assertEqual(res.of(chess_tool.stockfish()).status, res.OK)
            chesspage.front_address.return_value = "https://www.chess.com/game/live/5"
            self.assertEqual(res.of(chess_tool.stockfish()).status, res.REFUSED)
        self.assertIn("[chess] refused: address chess.com/game/live/#", out.getvalue())

    def test_talk_about_moves_is_not_cut_on_the_bot_page(self):
        with mock.patch.object(sight, "foreground_title", return_value="Play Bots - Chess.com"), \
                mock.patch.object(chesspage, "front_address", return_value=BOT_URL):
            self.assertFalse(checkpoint.person_help("Great move, knight to f3 is best."))


if __name__ == "__main__":
    unittest.main()
