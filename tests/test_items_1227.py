"""27 December, 11:50-12:03: a chess board written with dots and a move already on it, tabs asked for by place, "saved",
"closed" and "playing" said without a look, and a misheard name learned as a lesson."""
import unittest
from unittest import mock

import chess

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import claims, config, confirm, heardnames, mistakes, request, winapi, winfocus
from jarvis import result as res
from jarvis.tools import chess_tool, memory_tools, pc, tabs

# the placement the picture reader sent that day: dots for empty squares
DOTS = "rnbqkbnr/pp.ppppp/......../..p...../....P.../......../PPPP.PPP/RNBQKBNR"


def patched(test, target, name, value):
    patch = mock.patch.object(target, name, value)
    patch.start()
    test.addCleanup(patch.stop)


def board(placement, turn=chess.WHITE):
    out = chess.Board(None)
    out.set_board_fen(chess_tool._placement(placement))
    out.turn = turn
    out.set_castling_fen("KQkq")
    return out


class Chess(unittest.TestCase):
    def test_dots_are_read(self):
        self.assertEqual(chess_tool._placement(DOTS), "rnbqkbnr/pp1ppppp/8/2p5/4P3/8/PPPP1PPP/RNBQKBNR")
        self.assertEqual(chess_tool._fit_move(board(DOTS), "c3", True)[1:], ("c3", ""))

    def test_a_move_already_on_the_board_is_judged_from_before_it(self):
        after = board("rnbqkbnr/pp1ppppp/8/2p5/4P3/2P5/PP1P1PPP/RNBQKBNR")  # c3 is on it, and White was guessed to move
        before, move, note = chess_tool._fit_move(after, "c3", True)
        self.assertEqual((move, before.turn, before.piece_at(chess.C2).symbol()), ("c3", chess.WHITE, "P"))
        self.assertIn("already on the board", note)

    def test_a_capture_already_played_is_not_guessed_back(self):
        after = board("rnbqkbnr/pp1ppppp/8/2P5/8/8/PPPP1PPP/RNBQKBNR")
        now, move, note = chess_tool._fit_move(after, "exc5", True)
        self.assertEqual((move, now.turn), ("", chess.BLACK))
        self.assertIn("cannot grade it", note)

    def test_an_unclear_turn_follows_the_move(self):
        fitted, move, note = chess_tool._fit_move(board(DOTS), "d6", True)
        self.assertEqual((fitted.turn, move), (chess.BLACK, "d6"))
        self.assertIn("Black", note)

    def test_a_move_that_fits_nothing_says_why(self):
        with self.assertRaisesRegex(ValueError, "does not fit the board I read"):
            chess_tool._fit_move(board(DOTS), "Qh8", True)


class TabsByPlace(unittest.TestCase):
    def setUp(self):
        self.row, self.front = ["Inbox - 1 unread", "GitHub", "YouTube", "Maps"], 1
        patched(self, tabs, "read_tabs", lambda: list(self.row))
        patched(self, tabs, "_select", self.select)
        patched(self, tabs.pc, "_call", self.close_key)
        patched(self, tabs.pc, "wait_for_change", lambda *a, **k: None)

    def select(self, index, name):
        self.front = index
        return True

    def close_key(self, *args, **kwargs):
        del self.row[self.front]
        return res.ok("Pressed.", "sent")

    def test_places(self):
        for said, places in (("first", [0]), ("the first tab", [0]), ("1", [0]), ("tab 2", [1]), ("3rd", [2]), ("last", [3]),
                             ("second last", [2]), ("last two tabs", [2, 3]), ("first two", [0, 1]), ("GitHub", []), ("9", [])):
            self.assertEqual(tabs.positions(said, 4), places, said)

    def test_go_to_the_first_tab(self):
        out = tabs.pc_tabs("switch", ["1"])  # "1 unread" holds a 1 too: the place wins
        self.assertEqual((out.status, self.front), (res.OK, 0))
        self.assertEqual(tabs.pc_tabs("switch", ["last"]).status, res.OK)
        self.assertEqual(self.front, 3)

    def test_close_by_place(self):
        out = tabs.pc_tabs("close", ["first", "last"])
        self.assertEqual((str(out), self.row), ("Closed 2 tabs.", ["GitHub", "YouTube"]))

    def test_a_tab_that_stayed_is_not_counted(self):
        patched(self, tabs.pc, "_call", lambda *a, **k: res.ok("Pressed.", "sent"))  # the key goes out, nothing closes
        out = tabs.pc_tabs("close_last", ["2"])
        self.assertEqual(out.status, res.FAILED)
        self.assertIn("still open", out.say)


class CheckedBeforeSaid(unittest.TestCase):
    def setUp(self):
        claims.done.clear()
        self.addCleanup(claims.done.clear)

    def ran(self, words, *calls):
        req = request.Request(words)
        for name, args, result in calls:
            req.record(name, args, result)
        return req

    def test_closed_and_saved_need_their_proof(self):
        steps = {"steps": ["press ctrl+s", "press alt+f4"]}
        unsure = res.partial("Done. But I can't check that it saved.", "save_unproved", say="I did the steps, but I can't check that it saved.")
        req = self.ran("close notepad and save", ("pc_steps", steps, unsure))
        for text in ("Notepad is closed, and your progress has been saved.", "Your progress has been saved."):
            self.assertNotEqual(claims.unproven(req, text), "", text)
        self.assertNotEqual(claims.unproven(self.ran("hello"), "Both Notepad windows are now closed."), "")
        done = self.ran("close it", ("pc_press", {"keys": "alt+f4"}, res.ok("Closed Notepad.", "the window is gone")))
        self.assertEqual(claims.unproven(done, "Notepad is closed."), "")
        self.assertEqual(claims.unproven(None, "The shop is closed on Sundays."), "")

    def test_playing_needs_sound(self):
        said = "I have navigated to the channel and selected their most recent video for you."
        for sound, kind in ((False, "play"), (None, "play"), (True, "")):
            with mock.patch.object(winapi, "sound_playing", lambda: sound):
                self.assertEqual(claims.unproven(None, "The video is now playing."), kind, sound)
                claims.done.clear()
                self.assertEqual(claims.unproven(None, said), "act", sound)  # picked, but nothing opened it: sound proves nothing
        self.assertEqual(claims.unproven(None, "Is the video playing?"), "")

    def test_a_close_key_that_left_the_window_is_not_a_close(self):
        patched(self, winfocus, "exists", lambda handle: True)
        patched(self, pc, "PROOF_WAIT", 0.02)
        out = pc._close_proof("alt+f4", res.ok("Pressed.", "sent"), 7, "*Notes - Notepad", None)
        self.assertEqual((out.status, out.say), (res.UNCONFIRMED, "Notes - Notepad is still open."))

    def test_a_second_window_is_mentioned(self):
        patched(self, winfocus, "exists", lambda handle: False)
        patched(self, winfocus, "windows", lambda: [(8, "Untitled - Notepad")])
        out = pc._close_proof("alt+f4", res.ok("Pressed.", "sent"), 7, "Notes - Notepad", None)
        self.assertIn("still open", out.say)
        self.assertEqual(out.status, res.OK)


class MisheardNames(unittest.TestCase):
    def setUp(self):
        patched(self, heardnames, "_app_names", lambda: ["notepad", "java"])

    def test_jaws_is_never_learned(self):
        saved = []
        patched(self, mistakes, "save", lambda *a: saved.append(a))
        confirm.begin_turn()
        self.addCleanup(confirm.end_turn)
        patched(self, confirm, "current", lambda: request.Request("No, I meant open Jaws."))
        out = memory_tools.learn_correction("Open Jarvis", "Opened Jarvis", "Open Jaws")
        self.assertEqual((out.reason, saved), ("misheard", []))

    def test_a_real_other_app_is_learned(self):
        self.assertEqual(heardnames.misheard("Open Java", "Open Jarvis Opened Jarvis"), "")
        self.assertEqual(heardnames.misheard("Create a new tab in Notepad", "Opened Notepad without creating a new tab"), "")


if __name__ == "__main__":
    unittest.main()
