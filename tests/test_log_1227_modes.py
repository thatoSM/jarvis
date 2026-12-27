"""27 December, from logs\\jarvis.log: no game mode, no chess mode, the board is read off the screen when the text reader
finds none, the webcam stays off when you mean the screen, "done" needs the tool that does that exact thing, and a test
closes what it opened."""
import shutil
import types
import unittest
from pathlib import Path
from unittest import mock

import chess

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import checkpoint, claims, config, confirm, gpumanager, request, screenread, sight, testcleanup, winfocus
from jarvis import result as res
from jarvis.tools import camera_tool, chess_tool, pc

STOCKFISH = shutil.which("stockfish") or shutil.which("/usr/games/stockfish")


def patched(test, target, name, value):
    patch = mock.patch.object(target, name, value)
    patch.start()
    test.addCleanup(patch.stop)


def ran(words, *calls):
    req = request.Request(words)
    for name, args, result in calls:
        req.record(name, args, result)
    return req


FAILED = res.failed("Could not type there.", "not_typed", say="I could not type that.")
CLICKED = res.ok("Check: VERIFIED.", "the screen changed")


class NoFalseDone(unittest.TestCase):
    def setUp(self):
        claims.done.clear()
        self.addCleanup(claims.done.clear)

    def test_0952_typing_failed_so_it_is_not_typed_again(self):
        claims.done.add("pc_type_window")  # it did work earlier in the talk
        req = ran("type my name again", ("pc_type_window", {"window": "Notepad", "text": "Sam"}, FAILED))
        self.assertEqual(checkpoint.answer(req, "I have typed your name again."), "I could not type that.")

    def test_0952_nothing_ran_this_turn(self):
        claims.done.add("pc_type_window")
        for req in (None, ran("type my name again")):
            self.assertEqual(claims.unproven(req, "I have typed your name again."), "act")

    def test_the_newest_try_decides(self):
        req = ran("type it", ("pc_type", {}, res.ok("Typed.", "read back")), ("pc_type_window", {}, FAILED))
        self.assertEqual(claims.unproven(req, "I have typed your name."), "act")
        req = ran("type it", ("pc_type", {}, FAILED), ("pc_type_window", {}, res.ok("Typed.", "read back")))
        self.assertEqual(claims.unproven(req, "I have typed your name."), "")

    def test_0953_clicking_close_saves_nothing(self):
        req = ran("close notepad", ("pc_click", {"x": 1, "y": 1}, res.ok("Check: VERIFIED.", "the screen changed")))
        for said in ("Your work has been saved.", "I've saved it.", "Saved."):
            self.assertEqual(claims.unproven(req, said), "save", said)
        self.assertEqual(claims.unproven(req, "I have closed Notepad."), "")

    def test_a_real_save_step_may_be_said(self):
        for name, args, result in (("pc_press", {"keys": "ctrl+s"}, res.ok("Saved.", "the unsaved mark is gone")),
                                   ("pc_use", {"control": "Save"}, res.ok("Check: VERIFIED.", "the screen changed")),
                                   ("pc_steps", {"steps": ["click File", "click Save"]}, res.ok("All done.", "each step was sent"))):
            self.assertEqual(claims.unproven(ran("save it", (name, args, result)), "Your work has been saved."), "", name)
        sent = res.ok("All done.", "each step was sent")  # ctrl+s went out, but nothing showed that it saved
        self.assertEqual(claims.unproven(ran("save it", ("pc_steps", {"steps": ["press ctrl+s"]}, sent)), "Your work has been saved."), "save")
        for name, args in (("pc_use", {"control": "Don't save"}), ("pc_use", {"control": "Save as"}), ("pc_press", {"keys": "alt+f4"})):
            req = ran("close it", (name, args, res.ok("Check: VERIFIED.", "the screen changed")))
            self.assertEqual(claims.unproven(req, "Your work has been saved."), "save", str(args))


class NoModes(unittest.TestCase):
    def test_a_game_blocks_input_and_nothing_else(self):
        patched(self, gpumanager, "game_running", lambda: True)
        patched(self, winfocus, "front_program", lambda: None)
        self.assertEqual(pc._guard("Click", {"loc": [1, 1]}).reason, "game")
        self.assertIsNone(pc._guard("Screenshot", {}))
        self.assertIsNone(sight.picture_block("Some Game"))

    def test_a_chess_page_no_longer_pauses_sight(self):
        for title in ("Analysis board • lichess.org - Google Chrome", "Play Stockfish level 3 • lichess.org"):
            self.assertIsNone(sight.is_sensitive(title), title)
        self.assertFalse(Path(config.ROOT / "jarvis" / "chesscoach.py").exists())
        self.assertFalse(Path(config.ROOT / "jarvis" / "gamemode.py").exists())

    def test_no_move_is_praised_in_a_game_against_a_person(self):
        patched(self, sight, "foreground_title", lambda: "Play magnus • lichess.org - Google Chrome")
        self.assertIn(checkpoint.NO_CHESS, checkpoint.no_chess(None, "Knight to f3 is the best move."))
        patched(self, sight, "foreground_title", lambda: "Analysis board • lichess.org - Google Chrome")
        self.assertEqual(checkpoint.no_chess(None, "Knight to f3 is the best move."), "Knight to f3 is the best move.")


class Board(unittest.TestCase):
    """09:57: "[chess] no board: the tab title carries no board", and nothing else happened."""

    def setUp(self):
        patched(self, sight, "foreground_title", lambda: "My game - Paint")
        patched(self, chess_tool.winfocus, "front", lambda: 1)
        patched(self, chess_tool, "_picture", lambda: b"jpeg")
        self.seen = {"placement": chess.STARTING_BOARD_FEN, "turn": "w", "bottom": "white", "person": False}
        patched(self, screenread, "_model_call", lambda images, prompt: __import__("json").dumps(self.seen))

    @unittest.skipUnless(STOCKFISH, "no Stockfish here")
    def test_no_board_as_text_so_the_picture_is_read(self):
        patched(self, config, "CHESS_ENGINE", STOCKFISH)
        reply = chess_tool.stockfish("e4")
        self.assertEqual(reply.status, res.OK, str(reply))
        self.assertIn("from a picture", reply)
        self.assertIn("Stockfish's best move for White", reply)

    def test_a_person_in_the_picture_is_refused(self):
        self.seen["person"] = True
        self.assertEqual(chess_tool.stockfish().reason, "person_game")

    def test_no_board_in_the_picture_is_said(self):
        self.seen["placement"] = ""
        self.assertEqual(chess_tool.stockfish().reason, "no_board")


class NotTheWebcam(unittest.TestCase):
    def test_the_screen_is_meant(self):
        for words in ("look at this chess board", "watch my screen", "can you see this page"):
            confirm.begin_turn(words)
            for reply in (camera_tool.camera_watch(True), camera_tool.camera_look(words)):
                self.assertEqual(reply.status, res.REFUSED, words)


class TestsCloseWhatTheyOpen(unittest.TestCase):
    def test_an_app_jarvis_opened_for_a_test_is_closed(self):
        self.addCleanup(testcleanup.asked_for.clear)
        windows = [(1, "My letter - Word", "x")]
        snap = testcleanup.Snapshot(windows=lambda: list(windows), saved_tabs=set, wait=lambda s: None,
                                    close=lambda hwnd: windows.remove(next(w for w in windows if w[0] == hwnd)))
        ran("open settings", ("open_app", {"app_name": "Settings"}, res.ok("Opened.", "the window is there")))
        windows += [(2, "Settings", "x"), (3, "A window you opened", "x")]
        closed, left = snap.cleanup(None)
        self.assertEqual(closed, ["Settings"])
        self.assertEqual([w[0] for w in windows], [1, 3])


if __name__ == "__main__":
    unittest.main()
