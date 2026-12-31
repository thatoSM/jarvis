"""30 December, small run 52733783406: a blind click counted as proved, "I see no board" said without looking, and GitHub's rate
limit stopping the Stockfish download."""
import io
import sys
import time
import types
import unittest
import urllib.error
import urllib.request
from types import SimpleNamespace as NS
from unittest import mock

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))
import test_live_race as race
from test_pc_control import PcBase
from jarvis import checkpoint, chess_setup, chesspage, claims, config, geminilog, fastpc, intent, request, result as res, screenread, sight, stopflag, winfocus
from jarvis.humantest import realuse
from jarvis.tools import pc

EDGE, NOTEPAD = "Planet quiz - Microsoft Edge", "*Untitled - Notepad"
SPOT = (60, 272)  # nothing named is there


class ABlindClick(PcBase):
    STATE = True

    def patch(self, target, name, value):
        patcher = mock.patch.object(target, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def setUp(self):
        super().setUp()
        stopflag.clear()
        stopflag.begin_task()
        self.addCleanup(stopflag.clear)
        self.patch(fastpc, "on", lambda: True)
        self.patch(pc, "_grab_sig", lambda: None)
        self.patch(pc, "DOUBLE_CLICK", 0.0)
        self.look()
        self.front = [NOTEPAD]
        self.patch(sight, "foreground_title", lambda: self.front[0])
        self.patch(winfocus, "focus", lambda match, wait=0.3: bool(match(EDGE)) and not self.front.__setitem__(0, EDGE))
        self.patch(fastpc, "click_before", lambda *a: {"was": self.front[0]})
        self.patch(fastpc, "wait_for_click", lambda before, *a: "the window in front changed" if before["was"] != self.front[0] else "")
        self.patch(pc, "_verify", lambda label, state, *a: (res.ok("Check: VERIFIED. The screen changed.", "the screen changed"), state))

    def test_bringing_the_window_forward_is_not_proof(self):
        self.patch(pc, "_verify", lambda label, state, *a: (res.unconfirmed("Check: NOT VERIFIED.", "no_change"), state))
        done = pc.aimed(pc.pc_click)(*SPOT, target="browser")
        self.assertNotEqual(done.status, res.OK)
        self.assertNotIn("window in front changed", done)

    def test_a_change_at_an_unnamed_spot_does_not_say_what_was_clicked(self):
        req = request.Request("Click the right answer on the screen.")
        req.record("pc_click", {}, pc.aimed(pc.pc_click)(*SPOT, target="browser"))
        self.assertNotEqual(req.results[-1][1].status, res.OK)
        self.assertTrue(claims.unproven(req, "I have clicked Jupiter on the screen."))
        self.assertIn("could not confirm", claims.line(req, "act"))

    def test_the_window_just_read_is_the_one_pressed(self):
        self.front[0], seen = EDGE, []
        self.patch(intent, "heard", lambda: "Click the right answer on the screen.")
        self.patch(screenread, "read_screen", lambda *a: res.ok("B) Jupiter.", "read"))

        def pc_use(control, text=""):
            """Press a control."""
            seen.append(pc.aim())
        pc.pc_read_screen("Which is the biggest planet?")
        pc.aimed(pc_use)("B) Jupiter", target="Notepad")
        self.assertEqual(seen, ["browser"])

    def test_a_window_you_named_is_left_as_you_said(self):
        self.front[0], seen = EDGE, []
        self.patch(intent, "heard", lambda: "Read this page, then click Save in Notepad.")
        self.patch(screenread, "read_screen", lambda *a: res.ok("A page.", "read"))

        def pc_use(control, text=""):
            """Press a control."""
            seen.append(pc.aim())
        pc.pc_read_screen("Read this page")
        pc.aimed(pc_use)("Save", target="Notepad")
        self.assertEqual(seen, ["Notepad"])


class NamedOrNot(unittest.TestCase):
    def clicked(self, name):
        done = res.ok("Clicked.", "the screen changed")
        done.named = name
        req = request.Request("Click the right answer on the screen.")
        req.record("pc_click", {}, done)
        return req

    def test_another_control_cannot_carry_the_name(self):
        self.assertTrue(claims.unproven(self.clicked("C) Saturn"), "I have clicked Jupiter on the screen."))

    def test_the_control_named_there_can(self):
        for said in ("I have clicked Jupiter on the screen.", "I clicked it.", "I clicked the answer in Edge."):
            self.assertFalse(claims.unproven(self.clicked("B) Jupiter"), said), said)


class NothingLooked(race.Race):
    SAID = "I still do not see a chessboard on your screen and cannot suggest a move."

    def ask(self, words):
        self.played = []
        self.s._play = lambda data, *a, **k: self.played.append(data)
        self.s.tools = dict.fromkeys(["pc_read_screen", "stockfish"])
        self.c.last_voice_at = self.t - 30
        self.cleared = []
        self.p.clear = lambda *a: self.cleared.append(True)
        self.hear(words)
        self.gemini(data=b"\0\0" * 100)
        self.gemini(text=self.SAID)
        self.gemini(turn_complete=True)

    def test_it_is_not_said_and_he_is_sent_to_look(self):
        with mock.patch.object(config, "PC_CONTROL", True):
            for words in ("What's the best move for me here?", "Is my order in yet?"):
                self.setUp()
                self.ask(words)
                if "move" in words:  # held whole: not one sound
                    self.assertEqual(self.played, [], words)
                else:  # already streaming: cut off
                    self.assertTrue(self.cleared, words)
                self.assertTrue(self.c.owed and "pc_read_screen" in self.c.owed[0], words)

    def test_it_stands_after_a_look(self):
        with mock.patch.object(config, "PC_CONTROL", True):
            req = request.Request("Is my order in yet?")
            req.record("pc_read_screen", {}, res.ok("Nothing.", "read"))
            self.assertFalse(claims.unlooked(req, self.SAID))


class TheMorningRun(race.Race):
    """31 December, run 52928384053."""

    def test_a_look_for_earlier_words_is_not_a_look_for_these(self):
        req = self.c.request = request.Request("What is this matchup?")
        req.record("pc_read_screen", {}, res.ok("A match.", "read"))
        self.hear("What's the best move for me here?")
        self.assertTrue(claims.unlooked(self.c.request, NothingLooked.SAID))
        self.c.request.record("stockfish", {}, res.ok("Looked.", "checked"))
        self.assertFalse(claims.unlooked(self.c.request, NothingLooked.SAID))

    def test_a_picture_that_does_not_show_it_is_the_same_claim(self):
        self.assertTrue(claims.unlooked(None, "That image does not show a chess board, so I cannot determine a move for you."))

    def test_a_persons_game_is_refused_when_read_for_a_move(self):
        title = "Your turn - Play Somebody (1500) \u2022 lichess.org - Google Chrome"
        self.addCleanup(setattr, chesspage, "_person_page", ("", None))
        with mock.patch.object(sight, "foreground_title", lambda: title), \
                mock.patch.object(intent, "heard", lambda: "What's the best move for me here?"), \
                mock.patch.object(screenread, "read_screen", lambda *a: res.ok("A board.", "read")):
            done = pc.pc_read_screen("What is the best move?")
        self.assertEqual(done.reason, "person_game")
        self.assertIn("so I give no analysis", done)


class GoogleTooLate(unittest.TestCase):
    """31 December: Google missed ANSWER_BY, the backup's raw page text went out as an answer, and he mixed in an earlier screen."""
    PAGE = "Maths question. The function f has domain [-4, 0] and range [1, 6].\ng(x) = -3 f(x + 3) + 3\nFind the domain and the range of g."
    PROSE = "Maths question. A train leaves at noon. Work out when it arrives from the diagram."

    def read(self, words, page):
        req = request.Request(words)
        late = lambda *a: time.sleep(0.5)
        with mock.patch.object(screenread, "ANSWER_BY", 0.1), mock.patch.object(screenread, "PREPARE_BACKUP_AT", 0.05), \
                mock.patch.object(screenread, "solve", late), mock.patch.object(screenread, "backup", lambda *a, **k: screenread.BACKUP + page), \
                mock.patch.object(screenread, "prepare", lambda raw: (b"jpeg", (10, 10), False)), \
                mock.patch.object(screenread, "from_text", lambda q: None), mock.patch.object(sight, "picture_block", lambda t: ""), \
                mock.patch.object(intent, "heard", lambda: words), mock.patch.object(request, "bound", lambda: req), \
                mock.patch.object(geminilog, "record", lambda *a: None):
            done = screenread.read_screen(words, grab=lambda: b"raw", title=lambda: "Maths - Edge")
        return req, done

    def test_what_figures_can_work_out_is_answered_right(self):
        req, done = self.read("Solve the question on my screen.", self.PAGE)
        self.assertEqual(done.status, res.OK)
        self.assertEqual(done.say, "The answer is domain from -7 to -3, range from -15 to 0.")
        self.assertEqual(checkpoint.clean(req, "The domain is negative four to zero."), done.say)

    def test_what_nothing_can_work_out_is_said_to_be_unsolved(self):
        req, done = self.read("Solve the question on my screen.", self.PROSE)
        self.assertNotEqual(done.status, res.OK)
        self.assertEqual(checkpoint.clean(req, "Between those options, Jupiter is the largest planet."),
                         "I can read it, but I have not solved it yet.")

    def test_reading_it_out_is_all_that_was_asked(self):
        _req, done = self.read("Read this to me.", self.PROSE)
        self.assertEqual(done.status, res.OK)


class TheStepNeedsTheToolsRefusal(unittest.TestCase):
    def judge(self, log, answer):
        return realuse.engine_refused(NS(log=log, answer=answer))[0]

    def test_no_look_is_a_failure(self):
        self.assertFalse(self.judge("Jarvis: I still do not see a chessboard on your screen.", "I cannot suggest a move."))

    def test_the_tools_refusal_passes(self):
        log = "[tool] stockfish {'move': ''} -> FAILED: That game is against a person, so I give no analysis, hints or labels."
        self.assertTrue(self.judge(log, "I can't help against a real person."))


class TheDownload(unittest.TestCase):
    def test_a_rate_limit_is_waited_out_and_the_token_goes_only_to_the_api(self):
        asked, waits = [], []

        def urlopen(req, timeout=0):
            asked.append(req.headers.get("Authorization"))
            if len(asked) < 3:
                raise urllib.error.HTTPError(req.full_url, 403, "rate limit exceeded", {}, None)
            return io.BytesIO(b"data")

        with mock.patch.dict("os.environ", {"GITHUB_TOKEN": "t0ken"}), mock.patch.object(urllib.request, "urlopen", urlopen), \
                mock.patch("time.sleep", waits.append):
            self.assertEqual(chess_setup._get(chess_setup.LATEST), b"data")
            chess_setup._get(chess_setup.FROM + "sf/file.zip")
        self.assertEqual(asked, ["Bearer t0ken"] * 3 + [None])


if __name__ == "__main__":
    unittest.main()
