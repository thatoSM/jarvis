"""Three fixes: a transcript with lost spaces is still the line, "n b3" is a knight, and nothing is ever clicked or typed
in a chess game against a person."""
import unittest
from unittest import mock

import chess

from test_pc_control import SCREEN, PcBase  # first: it sets the test database and PC_CONTROL

from jarvis import checkpoint, chesscoach, chesspage, confirm, reader, request, rules, sight, voicetyping, winsearch
from jarvis import result as res
from jarvis.tools import pc

LIVE = "Play magnus • lichess.org - Google Chrome"
COMPUTER = "Play Stockfish level 3 • lichess.org - Google Chrome"
LINE = "Best: d5 is the move. knight on c6 is good, not bad."


class Voice(unittest.TestCase):
    def test_lost_spaces_are_the_same_line(self):
        for line, heard in (("Best is d5.", "Best is d5."), ("d5 is good.", "d5is good."),
                            ("Move the knight on c6.", "Move the knighton c6."), (LINE, LINE.replace(" ", "").replace(".", ". "))):
            self.assertTrue(reader.same(line, heard), heard)

    def test_wrong_words_still_fail(self):
        line = "Move the knight on c6, it is good."
        for heard in ("Move the knighton c5, itis good.", "Move the bishopon c6, itis good.",
                      "Move the knighton c6, it isnot good.", "Move the knighton c6, itis a blunder."):
            self.assertFalse(reader.same(line, heard), heard)

    def test_numbers_never_merge(self):
        self.assertFalse(reader.same("It costs about 1.5 pawns.", "It costs about 15 pawns."))


class Knight(unittest.TestCase):
    def moves(self, said, board=None):
        board = board or chess.Board()
        return [board.san(m) for m in chesscoach.parse_move(said, board)]

    def test_lone_n_is_a_knight(self):
        board = chess.Board()
        board.push_san("e4"), board.push_san("e5")
        for said in ("n f3", "en f3", "N. f3", "n to f3", "nf3", "n-f3"):
            self.assertEqual(self.moves(said, board), ["Nf3"], said)

    def test_illegal_knight_is_never_the_pawn(self):
        for said in ("n b3", "en b3", "nb3", "n to b3"):
            self.assertEqual(self.moves(said), [], said)

    def test_the_pawn_move_is_never_judged_instead(self):
        found = chesspage.Position(chess.Board(), [])
        with mock.patch.object(chesscoach, "read_page", lambda fresh=False: found):
            reply = chesscoach.verdict("n b3")
            self.assertIn("I can't see the latest board.", str(reply))
            with mock.patch.object(chesscoach, "judge", side_effect=AssertionError("the pawn move was judged")):
                for two in (("my move is n b3", "my move is b3"), ("my move is b3", "my move is n b3")):
                    self.assertIn("I can't see the latest board.", str(chesscoach._either(*two, None, None)), two)


class Front:
    def front(self, title):
        patch = mock.patch.object(sight, "foreground_title", lambda: title)
        patch.start()
        self.addCleanup(patch.stop)

    def sent(self):
        return [c for c in self.calls() if c.get("name", c.get("tool")) in ("Click", "Type", "Shortcut")]


class PersonGame(Front, PcBase):
    def setUp(self):
        super().setUp()
        pc.remember_screen(SCREEN.replace('window "Chrome"', f'window "{LIVE}"'))
        self.addCleanup(pc.forget_screen)
        self.front(LIVE)

    def test_get_that_option_on_the_board_gives_zero_clicks(self):
        confirm.begin_turn("Get that option on the board")
        click = request.recorded(pc.pc_click)
        for x, y in ((650, 400), (123, 456), (600, 400)):
            self.assertEqual(click(x, y).status, res.REFUSED)
        request.recorded(pc.pc_steps)(["click 650,400"])
        self.assertEqual(self.sent(), [])
        self.assertEqual(self.confirm.asked, [])  # nothing to say yes to

    def test_keys_and_typing_are_refused(self):
        with mock.patch.object(winsearch, "_keys", side_effect=AssertionError("a key was sent")):
            for result in (pc.pc_press("enter"), pc.pc_press("ctrl+l"), pc.pc_type("e4", 300, 200),
                           pc.pc_close_tab("magnus"), pc.pc_steps(["press tab"]), winsearch.run("notepad")):
                self.assertIn("against a person", str(result))
            winsearch.type_text("e4")
            winsearch.press("enter")
        self.assertTrue(voicetyping.refusal())
        self.assertEqual(rules.input_blocked({"app": "chrome"}, LIVE, "chrome.exe", game=False, cheat=False), "that is on the never list")
        self.assertEqual(self.sent(), [])

    def test_last_check_holds_when_everything_before_it_said_yes(self):
        for name, args in (("Click", {"loc": [650, 400]}), ("Type", {"loc": [300, 200], "text": "x"}), ("Shortcut", {"shortcut": "enter"})):
            self.assertEqual(pc._call(name, args).reason, "person_game")
        self.assertEqual(self.sent(), [])

    def test_games_against_the_computer_are_just_clicked(self):
        pc.remember_screen(SCREEN.replace('window "Chrome"', f'window "{COMPUTER}"'))
        self.front(COMPUTER)
        self.assertIsNone(pc._click_risk(123, 456))  # your FINAL JOB list: a board click is not on it


class ClickThatWorked(unittest.TestCase):
    def test_it_is_never_said_not_to_have_happened(self):
        req = request.Request("click play")
        req.record("pc_click", {}, res.ok("Check: VERIFIED.", "the screen changed"))
        req.record("pc_click", {}, res.failed("The screen changed", "screen_changed", say="The screen changed, so I did not click."))
        self.assertNotIn("did not click", checkpoint.answer(req, "I did not click it."))
        self.assertIn("I clicked", checkpoint.answer(req, "The click did not work."))

    def test_without_a_later_failure(self):
        req = request.Request("click play")
        req.record("pc_click", {}, res.ok("Check: VERIFIED.", "the screen changed"))
        for text in ("I couldn't click it.", "Nothing happened.", "That didn't work."):
            self.assertEqual(checkpoint.answer(req, text), checkpoint.CLICKED, text)


if __name__ == "__main__":
    unittest.main()
