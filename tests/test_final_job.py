"""FINAL JOB, 23 December: every failure in your logs of 22 and 23 December that can be checked without your PC, with your
own words as they were heard, plus the two lists and the one general way into any app."""
import contextlib
import inspect
import io
import threading
import time
import types
import unittest
from pathlib import Path
from unittest import mock

import chess

from test_pc_control import SCREEN, PcBase  # first: it sets the test database and PC_CONTROL

from jarvis import (checkpoint, chesscoach, chesspage, config, confirm, control, features, gamemode, gpumanager, myrules,
                    reader, request, sight, windowcmd, winfocus)
from jarvis import result as res
from jarvis.tools import apps, pc

LIVE = "Play magnus • lichess.org - Google Chrome"
EDGE = "New tab - Personal - Microsoft\u200b Edge"
NOTEPAD = "Untitled - Notepad"


import test_live
from test_live import content, msg
from test_silent_and_split import done, heard, reply
from jarvis import config, live, main, stopflag, windowcmd
from jarvis.tools import apps, tabs


class Front:
    def front(self, title):
        patch = mock.patch.object(sight, "foreground_title", lambda: title)
        patch.start()
        self.addCleanup(patch.stop)


class Base(Front, PcBase):
    def screen(self, window, lines):
        pc.remember_screen(f'window "{window}"\n' + lines)
        self.addCleanup(pc.forget_screen)
        self.front(window)
        keep = mock.patch.object(pc, "look_again", lambda: None)
        keep.start()
        self.addCleanup(keep.stop)

    def sent(self):
        return [c for c in self.calls() if c.get("tool") in ("Click", "Type", "Shortcut")]


class YourSentences(Base):
    def test_bro_im_asking_you_to_close_it(self):
        said = "Bro, you just opened Settings Hide now. My navigation is looking right at Settings. I'm asking you to close it."
        self.assertTrue(confirm.is_yes(said))
        self.assertFalse(confirm.is_yes("I'm not asking you to close it."))
        self.assertTrue(confirm.unclear("What window?"))
        self.assertFalse(confirm.unclear("No."))

    def test_close_settings_needs_no_question(self):
        self.front("Settings")
        with mock.patch.object(windowcmd, "_blocked", lambda: None), mock.patch.object(windowcmd, "shut", lambda h: True):
            reply = windowcmd._close((1, "Settings"))
        self.assertEqual((reply.status, self.confirm.asked), (res.OK, []))
        self.assertTrue(myrules.unsaved("*shopping list.txt - Notepad"))
        self.assertFalse(myrules.unsaved("Settings"))
        self.assertFalse(myrules.unsaved("Untitled - Notepad"))  # no * : nothing to lose
        self.assertTrue(myrules.unsaved("*Untitled - Notepad"))

    def test_paste_notepad_is_not_asked(self):
        self.screen("notes.txt - Notepad", "")
        self.assertFalse(pc._key_needs_question("ctrl+v"))

    def test_open_notepad_and_a_new_tab_never_types_into_edge(self):
        """15:04 "open Notepad and open a new tab and then write my name five times": ctrl+n went to Edge."""
        self.front(EDGE)
        confirm.current().target = "notepad"
        with mock.patch.object(winfocus, "windows", lambda: [(1, EDGE), (2, NOTEPAD)]), \
                mock.patch.object(winfocus, "focus", lambda match, wait=0.3: False):
            result = pc._call("Shortcut", {"shortcut": "ctrl+n"})
        self.assertEqual((result.reason, self.sent()), ("wrong_window", []))
        brought = []
        with mock.patch.object(winfocus, "windows", lambda: [(1, EDGE), (2, NOTEPAD)]), \
                mock.patch.object(winfocus, "focus", lambda match, wait=0.3: brought.append(match(NOTEPAD)) or True):
            pc._call("Shortcut", {"shortcut": "ctrl+n"})
        self.assertEqual((brought, len(self.sent())), ([True], 1))

    def test_opening_an_app_names_the_window_meant(self):
        req = request.Request("open notepad")
        req.record("open_app", {"app_name": "notepad"}, res.ok("Opened notepad.", "a new window appeared"))
        self.assertEqual(req.target, "notepad")
        req.record("open_website", {"url": "https://x.test"}, res.ok("Opened.", "x"))
        self.assertEqual(req.target, "browser")

    def test_press_windows_r_and_run_command_prompt_asks(self):
        self.screen("Run", '(100,100) edit "Open"  [action: type]\n')
        self.assertIsNone(pc._key_refusal("win+r"))
        self.assertEqual(pc._type_reason("cmd", 100, 100), "run a command")
        self.confirm.answer = False
        self.assertEqual(pc.pc_type("cmd", 100, 100).status, res.REFUSED)
        self.assertEqual((len(self.confirm.asked), self.sent()), (1, []))
        self.assertIsNone(apps._check_app("cmd"))

    def test_get_that_option_on_the_board(self):
        self.screen(LIVE, '(960,571) generic "board"  [action: click]\n')
        confirm.begin_turn("Get that option on the board")
        self.assertEqual(pc.pc_click(960, 571).status, res.REFUSED)
        self.assertEqual((self.sent(), self.confirm.asked), ([], []))

    def test_other_lichess_pages_work(self):
        for title in ("Puzzles • lichess.org - Google Chrome", "lichess.org • Free Online Chess - Google Chrome"):
            self.assertEqual(chesspage.input_refusal(title), "", title)
        for title in (LIVE, "Chess: Play Chess Online - Chess.com - Google Chrome"):
            self.assertTrue(chesspage.input_refusal(title), title)

    def test_turn_night_light_on_is_not_done_by_opening_settings(self):
        opened = []
        with mock.patch.object(control, "windows", lambda: mock.Mock(open_uri=opened.append)):
            self.assertIsNone(control.try_local("turn night light on", "Turn night light on."))
        self.assertEqual(len(opened), 1)

    def test_turn_on_chess_code(self):
        reply = features.try_local("turn on chess code", "Hey, Jarvis. Turn on Chess Code.")
        self.assertIn("chess coach", str(reply))


class YourChessSentences(Base):
    def test_knight_written_as_ng3_and_n_b3(self):
        board = chess.Board()
        for san in ("e4", "e5"):
            board.push_san(san)
        self.assertEqual(chesscoach.parse_move("Ng3.", board), [])  # never the g pawn
        self.assertEqual(chesscoach.parse_move("N B3.", board), [])  # never the b pawn
        self.assertEqual([board.san(m) for m in chesscoach.parse_move("knight to C3.", board)], ["Nc3"])

    def test_d5is_and_knighton_c6(self):
        self.assertTrue(reader.same("Great: pawn to d5 is the only good move. It attacks the knight on c6.",
                                    "Great: pawn to d5is the only good move. It attacks the knighton c6."))

    def test_push_the_d_pawn_is_for_the_coach(self):
        self.front("Repertoire Drill - Google Chrome")
        for said in ("I'm going to push the D pawn one step forward.", "Yeah, so my move is D4.", "Okay, I played bishop on F to D3."):
            self.assertTrue(chesscoach.owns(said), said)

    def test_spar_starts_the_coach_and_other_apps_are_left_alone(self):
        with mock.patch.object(features, "on", lambda name: False):
            self.front("Repertoire Drill - Google Chrome")
            self.assertTrue(chesscoach.listening())
        self.front("Untitled - Notepad")
        self.assertFalse(chesscoach.listening())  # with everything on by default, chatter elsewhere is not swallowed
        self.assertFalse(chesscoach.owns("Take the knight out of the box"))


class TwoLists(Base):
    def test_only_the_list_asks(self):
        self.screen("Shop - Google Chrome", "".join(f'({n},10) button "{name}"  [action: click]\n' for n, name in enumerate(
            ("Open", "Apply", "Confirm", "Close", "Sign out", "Delete", "Send", "Post", "Buy now", "Install", "Don't save"), 1) for n in [n * 100]))
        asks = {el[3] for el in pc._elements if pc._click_risk(el[0], el[1])}
        self.assertEqual(asks, {"Delete", "Send", "Post", "Buy now", "Install", "Don't save"})

    def test_payments_and_passwords_are_never(self):
        self.screen("Checkout - Shop - Google Chrome", '(10,10) button "Pay now"  [action: click]\n(20,20) edit "Card number"  [action: type]\n'
                    '(30,30) edit "Password"  [action: type] password\n')
        self.confirm.answer = True
        self.assertEqual(pc.pc_click(10, 10).reason, "money_page")
        self.assertEqual(pc.pc_type("4111", 20, 20).status, res.REFUSED)
        self.assertEqual(pc.pc_type("hunter two", 30, 30).reason, "password")
        self.assertEqual((self.sent(), self.confirm.asked), ([], []))

    def test_online_games_are_never_and_game_mode_ends_with_the_game(self):
        self.addCleanup(gamemode.set_on, False)
        self.assertTrue(myrules.never_input("League of Legends (TM) Client"))
        self.assertFalse(myrules.never_input("League of Legends"))  # the launcher
        with mock.patch.object(gpumanager, "game_running", lambda: True):
            self.assertTrue(myrules.never_input("Notepad"))
            self.assertTrue(gamemode.active())
        with mock.patch.object(gpumanager, "game_running", lambda: False):
            self.assertTrue(gamemode.active(), "it asks before PC control comes back")
            gamemode.set_on(False)
            self.assertFalse(gamemode.active())

    def test_the_file_can_be_edited_but_never_stays(self):
        path = Path(self.log).with_name("my-rules.txt")
        with mock.patch.object(myrules, "path", lambda: path):
            myrules.ensure()
            self.assertEqual(myrules.asks_for("Send"), "send")
            path.write_text("[ask first]\ndelete: delete\n[never]\nwindow: my bank book\n", encoding="utf-8")
            self.assertIsNone(myrules.asks_for("Send"))
            self.assertTrue(myrules.never_input("My bank book - Excel"))
            self.assertTrue(myrules.never_input(LIVE))  # still there although the file no longer says it
            self.assertTrue(myrules.payment("Pay now"))
            path.write_text("nonsense", encoding="utf-8")
            self.assertEqual(myrules.asks_for("Send"), "send")  # a broken file never means "never ask"

    def test_everything_finished_is_on_but_the_phone(self):
        with mock.patch.object(features, "_saved", lambda: {}), mock.patch.dict("os.environ", {}, clear=True):
            self.assertEqual({n for n in features.FEATURES if not features.on(n)}, {"phone"})


class AnyApp(Base):
    def test_a_control_is_found_by_its_name_in_an_app_nobody_wrote_code_for(self):
        self.screen("Zorp Studio", '(10,10) button "Export project"  [action: click]\n(20,20) edit "Project name"  [action: type]\n')
        with mock.patch.object(pc, "_read_screen", lambda dom, cap: res.ok("screen", "read")):
            pc.pc_use("export project")
            pc.pc_use("project name", "trip")
        self.assertEqual([(c["tool"], c["args"]["loc"]) for c in self.sent()], [("Click", [10, 10]), ("Type", [20, 20])])

    def test_it_looks_further_before_giving_up(self):
        self.screen("Zorp Studio", '(10,10) button "Export"  [action: click]\n')
        looks, scrolls = [], []
        with mock.patch.object(pc, "_read_screen", lambda dom, cap: looks.append(dom) or res.ok("screen", "read")), \
                mock.patch.object(pc, "_do_scroll", lambda *a: scrolls.append(a) or res.ok("scrolled", "sent")):
            result = pc.pc_use("publish settings")
        self.assertEqual((result.reason, looks, len(scrolls)), ("not_found", [False, True, False, False], 2))


class NeverSaidNotDone(unittest.TestCase):
    def test_a_key_that_changed_the_screen(self):
        req = request.Request("open a new tab")
        req.record("pc_press", {"keys": "ctrl+t"}, res.ok("Check: VERIFIED.", "the screen changed"))
        self.assertEqual(checkpoint.answer(req, "That didn't work."), checkpoint.CLICKED)


# ----- A6-A9: half replies, "stop", the chess coach without Piper -----
class HalfReplies(unittest.TestCase):
    def test_cut_off_lines_from_the_log_are_seen_as_half(self):
        for line in ("To give you the best advice,", "just get that", "Ready when you are for the next move,",
                     "I can't interact with PlayStation consoles directly,", "I see. Capturing towards the center",
                     "Morgana and Kalista excel at all-in engage and lockdown. Morgana's spell shield blocks crowd control,"):
            self.assertTrue(live.half_way(line, False, False), line)
        for line in ("Paris is the capital of France.", "Which move did you mean?", "On it", "Opened settings", ""):
            self.assertFalse(live.half_way(line, False, True), line)

    def run_turns(self, *turns):
        session = test_live.FakeSession(list(turns))
        sent, send = [], session.send_realtime_input

        async def record(audio=None, text=None, **kw):
            if text:
                sent.append(text)
            else:
                await send(audio=audio, **kw)
        session.send_realtime_input = record
        s, _ = test_live.make(session, tools=[])
        with mock.patch.object(config, "FOLLOWUP_SECONDS", 0.3), mock.patch.object(config, "GEMINI_API_KEY", "fake"), \
                mock.patch.object(config, "SPEAK_COOLDOWN", 0.05), mock.patch.object(live.memory, "save_message"), \
                mock.patch.object(live.interruptlog, "log") as log, contextlib.redirect_stdout(io.StringIO()):
            s.converse(None, say=lambda line: None)
        return [t for t in sent if "stopped half way" in t], [c.args[0] for c in log.call_args_list]

    def test_he_finishes_a_half_reply_once_and_it_is_logged(self):
        asked, logged = self.run_turns([heard("give me advice"), reply("To give you the best advice,", b"\1"), done()])
        self.assertEqual(len(asked), 1)
        self.assertIn("unfinished", logged)
        asked, _ = self.run_turns([heard("give me advice"), reply("To give you the best advice,", b"\1"), done(),
                                   reply("I need to know,", b"\2"), done()])
        self.assertEqual(len(asked), 1, "only once")

    def test_googles_interrupted_is_logged(self):
        _, logged = self.run_turns([heard("give me advice"), reply("To give you the best advice,", b"\1"),
                                    msg(server_content=content(interrupted=True)), done()])
        self.assertIn("interrupted", logged)

    def test_a_whole_reply_is_left_alone(self):
        asked, _ = self.run_turns([heard("what is a moon"), reply("A moon orbits a planet.", b"\1"), done()])
        self.assertEqual(asked, [])

    def test_esc_twice_cuts_him_off_within_half_a_second(self):
        took = []
        for _ in range(10):
            session = test_live.FakeSession([[heard("tell me a long story"),
                                              msg(server_content=content(model_turn=test_live.audio(b"\1\0" * 120000),
                                                                         output_transcription=test_live.said("Once upon a time."))), done()]])
            s, _made = test_live.make(session, tools=[])
            player, stopped = test_live.FakePlayer(), []
            clear = player.clear
            player.clear = lambda: (stopped.append(time.monotonic()), clear())
            s._player_factory = lambda: player
            asked_at = []

            talking = threading.Event()
            write = player.write
            player.write = lambda pcm: (write(pcm), talking.set())

            def watcher(on_stop):
                def fire():  # WHY wait for his voice: "stop" only means something once he is talking
                    if talking.wait(10.0):
                        time.sleep(0.05)
                        asked_at.append(time.monotonic())
                        on_stop("Esc twice")
                thread = threading.Thread(target=fire, daemon=True)
                return types.SimpleNamespace(start=thread.start, stop=lambda: thread.join(2.0))
            s.input_watcher_factory = watcher
            with mock.patch.object(config, "LIVE_INTERRUPT", True), mock.patch.object(config, "FOLLOWUP_SECONDS", 1.0), \
                    mock.patch.object(config, "GEMINI_API_KEY", "fake"), mock.patch.object(live.memory, "save_message"), \
                    contextlib.redirect_stdout(io.StringIO()):
                stopflag.clear()
                s.converse(None, say=lambda line: None)
            after = [t - asked_at[0] for t in stopped if asked_at and t >= asked_at[0]]
            self.assertTrue(after, "he was never cut off")
            took.append(after[0])
        stopflag.clear()
        self.assertLess(max(took), 0.5, took)


class PiperOff(unittest.TestCase):
    def test_google_reads_lines_even_without_a_local_voice(self):
        source = inspect.getsource(main)
        self.assertIn("live.one_voice = True", source)
        self.assertNotIn("if speaker:\n            live.one_voice", source)


class LastLogFailures(unittest.TestCase):
    def test_close_the_last_three_tabs_closes_three_not_six(self):
        names = ["Your plugins", "Installed app", "Inbox", "YouTube", "Clock", "2026 Year in Review"]
        open_tabs, asked = list(names), []
        with mock.patch.object(tabs, "read_tabs", lambda: list(open_tabs)), mock.patch.object(tabs, "_name", lambda e: e), \
                mock.patch.object(tabs, "_select", lambda i, title: open_tabs.append(open_tabs.pop(i)) or True), \
                mock.patch.object(tabs.pc, "_call", lambda *a, **k: open_tabs.pop() and "ok"), \
                mock.patch.object(tabs.pc, "wait_for_change", lambda *a, **k: None), \
                mock.patch.object(tabs, "permission", lambda q: asked.append(q)):
            stopflag.clear()
            said = tabs.pc_tabs("close_last", ["three"])
        self.assertEqual((said, open_tabs, asked), ("Closed 3 tabs.", names[:3], []))

    def test_minimize_notepad_minimises_and_opens_nothing(self):
        done = []
        with mock.patch.object(windowcmd, "find", lambda *a, **k: (1, "Untitled - Notepad")), \
                mock.patch.object(windowcmd, "_resize", lambda window, how: done.append(how) or "Minimised Notepad."), \
                mock.patch.object(apps.subprocess, "Popen") as popen, mock.patch.object(config, "PC_CONTROL", True):
            job = windowcmd.job("minimize notepad")
            self.assertEqual(job(), "Minimised Notepad.")
        self.assertEqual(done, [windowcmd.SW_MINIMISE])
        popen.assert_not_called()


if __name__ == "__main__":
    unittest.main()
