"""One test (or more) per failure of realtest run 1, with the arguments exactly as Gemini Live sends them. No real keys,
windows or Google: the desktop, the search box and the model are fakes."""
import asyncio
import os
import tempfile
import threading
import time
import types as pytypes
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "run1.db")
os.environ["PC_CONTROL"] = "1"

from jarvis import result as res
from jarvis import config, confirm, intent, live, names, screenread, stopflag, winfocus, winsearch
from jarvis.realtest import cases, run, score
from jarvis.request import Request
from jarvis import uia
from jarvis.tools import apps, pc, tabs
from tests.test_live import FakeConnect, FakePlayer, FakeSource, FakeTypes, content, msg, said
from tests.test_log_1153 import FakePC, Gemini, speaks, voice

live.LiveSession._types = lambda self: FakeTypes()


class Base(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        self.asked = []
        confirm.set_confirmer(lambda q: self.asked.append(q) or True)
        confirm.end_turn()
        self.addCleanup(confirm.set_confirmer, None)
        self.addCleanup(intent.set_user_text, None)
        self.addCleanup(pc.forget_screen)

    def patch(self, obj, name, value, **kw):
        patcher = mock.patch.object(obj, name, value, **kw)
        patcher.start()
        self.addCleanup(patcher.stop)

    def keyboard(self, front=""):
        """A fake keyboard and one window in front."""
        self.typed, self.pressed, self.front = [], [], front
        self.patch(winsearch, "type_text", self.typed.append)
        self.patch(winsearch, "press", self.press)
        self.patch(pc.sight, "foreground_title", lambda: self.front)

    def press(self, key):
        self.pressed.append(key)
        if key == "win":
            self.front = "Search"

    def desktop(self, desk):
        self.patch(pc, "_call", desk.call)
        self.patch(pc, "_read_screen", desk.read)
        self.patch(pc.sight, "foreground_title", desk.title)
        self.patch(pc, "look_again", lambda: desk.read() and None)
        desk.read()


class Lists(Base):
    """A. list[str] was declared as "string", so Live sent one text."""

    def test_live_and_ollama_get_real_arrays(self):
        decl = {d["name"]: d for d in live.function_declarations([pc.pc_steps, pc.pc_tabs])}
        for tool, name in (("pc_steps", "steps"), ("pc_tabs", "names")):
            schema = decl[tool]["parameters"]["properties"][name]
            self.assertEqual((schema["type"], schema.get("items")), ("ARRAY", {"type": "STRING"}), tool)

    def test_steps_sent_as_one_text_all_run(self):
        desk = FakePC("Paint", [(160, 811, "button", "Brush")])
        self.desktop(desk)
        self.patch(config, "PC_STATE_IN_REPLY", False)
        reply = pc.pc_steps("click 160,811")
        self.assertIn("All 1 steps", reply)
        desk.done.clear()
        reply = pc.pc_steps("press ctrl+l, wait 1\nscroll down 3")
        self.assertIn("All 3 steps", reply)

    def test_text_left_over_after_a_click_is_refused_not_swallowed(self):
        desk = FakePC("Paint", [(160, 811, "button", "Brush")])
        self.desktop(desk)
        reply = pc.pc_steps("click 160,811 press ctrl+s type 1,1 hello")
        self.assertIn("Nothing was done", reply)
        self.assertEqual(desk.done, [])

    def test_a_tab_name_sent_as_text_is_not_split_into_letters(self):
        wanted = []
        self.patch(tabs, "close", lambda names, *a, **k: wanted.extend(names) or "ok")
        tabs.pc_tabs("close", "GitHub")
        tabs.pc_tabs("close", "Speedtest, YouTube")
        self.assertEqual(wanted, ["GitHub", "Speedtest", "YouTube"])


class Tabs(Base):
    """B. Tabs come from Windows, not from the screen list."""

    def test_tabs_are_found_when_the_screen_list_has_none(self):
        from jarvis import uia
        desk = FakePC("", tabs=["Inbox jarvis-test", "GitHub jarvis-test - Memory usage - 18.8 MB"])
        self.patch(pc, "_call", desk.call)
        self.patch(pc, "_read_screen", lambda *a, **k: "screen")  # the Snapshot list shows no tabs at all
        self.patch(pc.sight, "foreground_title", lambda: f"{tabs._name(desk.tabs[desk.active])} - Google Chrome")
        self.patch(uia, "tabs", lambda handle: list(desk.tabs))
        self.patch(uia, "select_tab", desk.select)
        self.assertEqual(tabs.pc_tabs("close", ["GitHub"]), "Closed 1 tab.")
        self.assertEqual(desk.tabs, ["Inbox jarvis-test"])

    def test_browser_endings_are_not_part_of_the_name(self):
        for tail in (" - Memory usage - 18.8 MB", " \u2013 High memory usage - 1.2 GB", " - Audio playing", " - Sleeping tab"):
            self.assertEqual(tabs._name("GitHub" + tail), "GitHub", tail)

    def test_close_a_tab_never_opens_a_browser_or_a_tab(self):
        intent.set_user_text("Close the GitHub tab.")
        with mock.patch.object(apps.webbrowser, "open") as web, mock.patch.object(apps.subprocess, "Popen") as popen:
            apps.open_website("https://github.com")
            apps.open_app("chrome")
        web.assert_not_called()
        popen.assert_not_called()
        self.assertIn("did not press", pc._key_refusal("ctrl+t"))


class Keyboard(Base):
    """C. Typing without coordinates."""

    def setUp(self):
        super().setUp()
        from jarvis import uia
        self.uia = uia
        self.patch(winfocus, "focus", lambda match, wait=0.3: match(self.front))
        self.patch(pc.health, "screen_locked", lambda: False)
        self.patch(pc.health, "window_is_elevated", lambda: False)
        self.patch(uia, "focused", lambda: {"password": False, "name": "", "text": "".join(self.typed)})
        self.patch(uia, "display", lambda handle: "42")
        confirm.begin_turn("type it")

    def test_a_sum_is_typed_on_the_keyboard_and_the_display_is_read(self):
        self.keyboard("Calculator")
        self.assertEqual(pc.pc_type_window("Calculator", "6 x 7"), "Calculator shows 42 after typing 6*7=.")
        self.assertEqual((self.typed, self.pressed, self.asked), (["6*7="], ["esc"], []))

    def test_no_display_means_no_result_is_claimed(self):
        self.keyboard("Calculator")
        self.patch(self.uia, "display", lambda handle: None)
        req = Request("type one plus one")
        req.record("pc_type_window", {"window": "Calculator", "text": "1+1="}, pc.pc_type_window("Calculator", "1+1="))
        self.assertTrue(req.false_claim("I typed 1+1 for you."))

    def test_calculator_buttons_are_not_clicked(self):
        desk = FakePC("Calculator", [(200, 200, "button", "One")])
        self.desktop(desk)
        self.assertIn("pc_type_window", pc.pc_click(200, 200))
        self.assertIn("pc_type_window", pc.pc_steps(["click 200,200"]))
        self.assertEqual(desk.done, [])

    def test_two_lines_in_notepad_ask_nothing(self):
        self.keyboard("Untitled - Notepad")
        self.patch(self.uia, "text_area", lambda handle: {"name": "Text editor", "text": "".join(self.typed)})
        self.assertIn("box shows it", pc.pc_type_window("Notepad", "apples\nbananas"))
        self.front = "apples - Notepad"  # Windows 11 renames the tab after its first line
        self.assertFalse(pc._key_needs_question("enter"))
        self.assertEqual(self.asked, [])

    def test_never_into_a_password_box_or_a_command_window(self):
        self.keyboard("Command Prompt")
        confirm.set_confirmer(lambda question: False)  # running a command is on the ASK FIRST list
        self.assertIn("said no", pc.pc_type_window("Command Prompt", "dir"))
        self.front = "Sign up form"
        self.patch(self.uia, "focused", lambda: {"password": True, "name": "", "text": ""})
        self.assertIn("password", pc.pc_type_window("Sign up form", "hunter two"))
        self.assertEqual(self.typed, [])


class Claims(Base):
    """D. A failed or refused tool is never reported as done."""

    def test_the_sentence_is_checked_against_the_record(self):
        for name, result, claim in (
                ("pc_press", "I won't press win+r: it opens a command box or a system screen.", "I've opened the command prompt for you."),
                ("pc_type", "That is a password field. I never type passwords: please type it yourself.", "I typed 1+1."),
                ("pc_steps", "Done: 1 press ctrl+n. Stopped at step 2 ('x'): no. The remaining steps were NOT done.", "I typed apples and bananas."),
                ("windows_search", "I pressed Enter on Zed, but no new window appeared, so I cannot say it opened.", "Zed is open.")):
            req = Request("x")
            req.record(name, {}, result)
            self.assertTrue(req.false_claim(claim), name)
            self.assertFalse(req.false_claim("I could not do that."), name)

    def test_a_later_success_of_the_same_kind_clears_it(self):
        req = Request("open it")
        req.record("open_app", {}, res.failed("Nothing was opened: there is no app called x.", "not_found"))
        req.record("windows_search", {}, res.ok("Opened X.", "a new window"))
        self.assertFalse(req.false_claim("X is open."))

    def test_live_says_what_really_happened_instead(self):
        for name, value in (("FOLLOWUP_SECONDS", 0.5), ("LIVE_NO_SPEECH_SECONDS", 2.0), ("SIGHT", False),
                            ("GEMINI_API_KEY", config.GEMINI_API_KEY or "fake")):
            self.patch(config, name, value)
        gemini = Gemini("press windows R and run command prompt", [("open_app", {"app_name": "cmd & calc"})],
                        "I've opened the command prompt for you.")
        player, heard = FakePlayer(), []
        s = live.LiveSession(connect=FakeConnect(gemini), source_factory=FakeSource, player_factory=lambda: player,
                             tools=[apps.open_app], models=["live-a"], probe=lambda: True)
        s.say_local = heard.append
        lines = []
        s.converse(None, say=lines.append)
        self.assertEqual([chunk[0] for chunk in player.audio], [1], "only On it was played, not the false claim")
        self.assertEqual(len(heard), 1)
        self.assertIn("won't open it", heard[0])
        self.assertNotIn("opened the command prompt", " ".join(x for x in lines if x.startswith("Jarvis:")))


class OneAnswer(Base):
    """H. The two real repeats: a second answer in other words, after the first was given."""

    def run_it(self, calls, *answers, tools):
        for name, value in (("FOLLOWUP_SECONDS", 0.5), ("LIVE_NO_SPEECH_SECONDS", 2.0), ("SIGHT", False),
                            ("GEMINI_API_KEY", config.GEMINI_API_KEY or "fake")):
            self.patch(config, name, value)
        gemini = Gemini("open settings", calls, answers[0])
        original = gemini.send_tool_response

        async def more(function_responses):
            await original(function_responses)
            for n, text in enumerate(answers[1:], 2):
                gemini.queue.put_nowait(speaks(n, text))
        gemini.send_tool_response = more
        player = FakePlayer()
        s = live.LiveSession(connect=FakeConnect(gemini), source_factory=FakeSource, player_factory=lambda: player,
                             tools=tools, models=["live-a"], probe=lambda: True)
        s.say_local = lambda *_: None
        s.converse(None, say=lambda *_: None)
        return [chunk[0] for chunk in player.audio]

    def test_open_settings_is_answered_once(self):
        def open_app(app_name: str) -> str:
            return res.ok("Opened settings.", "checked")
        self.assertEqual(self.run_it([("open_app", {"app_name": "Settings"})], "I've opened Settings.",
                                     "The Settings window is on your screen now.", tools=[open_app]), [1, 11])

    def test_reading_the_screen_is_answered_once(self):
        def pc_read_screen(question: str = "") -> str:
            return res.ok("Question as read: f has domain [-4, 0].", "checked")
        self.assertEqual(self.run_it([("pc_read_screen", {})], "It says f has a domain from minus four to zero.",
                                     "On screen is a question about a function's domain and range.", tools=[pc_read_screen]), [1, 11])

    def test_on_it_split_in_two_is_joined(self):
        self.assertEqual(score.answers(["On", "it.", "Done."]), ["Done."])


class Search(Base):
    """E. Type and stop; Enter only on an installed app."""

    def test_type_in_the_search_bar_types_and_stops(self):
        self.keyboard("")
        self.patch(apps, "_can_verify", True)
        intent.set_user_text("Type notepad in the Windows search bar.")
        for call in (lambda: apps.windows_search("notepad"), lambda: apps.open_app("notepad")):
            self.typed.clear()
            self.assertIn("did not press Enter or open", call())
            self.assertEqual(self.typed, ["notepad"])
        self.assertNotIn("enter", self.pressed)
        self.assertIn("did not press Enter", pc._key_refusal("enter"))

    def test_a_web_result_is_never_entered(self):
        self.keyboard("")
        self.patch(names, "_installed", ["Character Map", "Notepad"])
        self.patch(winfocus, "windows", lambda: [])

        def read(dom, cap):
            pc._elements = [(1, 1, "list item", "See more search results for Zorblax Studio", "", "Search"),
                            (1, 2, "list item", "Zorblax Studio - Search the web", "", "Search")]
        self.patch(pc, "_read_screen", read)
        result = winsearch.run("Zorblax Studio", sleep=lambda s: None)
        self.assertIn("no installed app", result)
        self.assertNotIn("enter", self.pressed)

    def test_an_installed_app_is_entered_and_an_open_box_is_not_closed(self):
        self.keyboard("Search")
        self.patch(names, "_installed", ["Character Map"])
        self.patch(winfocus, "windows", lambda: [])
        self.patch(pc, "_read_screen", lambda dom, cap: setattr(pc, "_elements", [(1, 1, "list item", "Character Map, App", "", "Search")]))
        winsearch.run("Character Map", sleep=lambda s: None)
        self.assertEqual(self.pressed, ["enter"], "the Windows key would have closed the open search box")

    def test_no_new_window_is_logged_as_failed(self):
        req = Request("open x")
        req.record("windows_search", {}, "I pressed Enter on X, but no new window appeared, so I cannot say it opened.")
        self.assertTrue(req.calls[-1][3])


class Launchers(Base):
    """F. League takes longer than 6 seconds, and what shows up is the Riot Client."""

    def test_a_slow_launcher_is_not_called_a_failure(self):
        self.patch(names, "_installed", ["League of Legends"])
        self.patch(apps, "_can_verify", True)
        self.patch(winfocus, "focus", lambda match, wait=0.3: False)
        self.patch(winfocus, "windows", lambda: [])
        waited = []
        self.patch(apps, "_appeared", lambda before, seconds=None: waited.append(seconds))
        with mock.patch.object(apps.subprocess, "Popen"):
            result = apps.open_app("League of Legends game")
        self.assertGreater(waited[0], apps.APPEAR_SECONDS)
        self.assertLess(waited[0], config.TOOL_GIVE_UP)
        self.assertIn("I started league of legends", result)
        self.assertFalse(Request("x").false_claim(result))

    def test_the_riot_client_counts_as_league(self):
        self.patch(names, "_installed", ["League of Legends"])
        self.patch(apps, "_can_verify", True)
        self.patch(winfocus, "focus", lambda match, wait=0.3: match("Riot Client"))
        self.assertIn("already open", apps.open_app("League of Legends"))


def overloaded(*_a, **_k):
    raise screenread.GoogleDown("I couldn't read the screen because Gemini failed: 503 UNAVAILABLE.")


class Backup(Base):
    """G. The offline reader, only when Google really fails."""

    def setUp(self):
        super().setUp()
        from PIL import Image
        import io
        buf = io.BytesIO()
        Image.new("RGB", (300, 300), "white").save(buf, "PNG")
        self.png = buf.getvalue()
        from jarvis import offlinescreen
        self.used = []
        self.patch(offlinescreen, "read", lambda title=None, **k: self.used.append(1) or "I read this offline: f domain -4 0")

    def read(self, ask, question="solve the maths question"):
        return screenread.read_screen(question, grab=lambda: self.png, ask=ask, title=lambda: "page")

    def test_503_uses_the_backup_and_says_it_is_less_certain(self):
        answer = self.read(overloaded)
        self.assertIn("less certain", answer)
        self.assertIn("f domain", answer)

    def test_no_answer_at_all_uses_the_backup(self):
        self.assertIn("backup", self.read(lambda images, prompt: ""))

    def test_google_comes_back_on_the_next_request(self):
        self.read(overloaded)
        good = '{"transcript": "t", "answer": "7", "confident": true, "options": []}'
        self.assertIn("Answer: 7", self.read(lambda images, prompt: good))
        self.assertEqual(len(self.used), 1)

    def test_a_bad_key_or_quota_is_not_an_outage(self):
        for text in ("429 RESOURCE_EXHAUSTED", "403 PERMISSION_DENIED", "400 bad request"):
            self.assertFalse(screenread.google_down(RuntimeError(text)), text)
        self.assertTrue(screenread.google_down(RuntimeError("503 UNAVAILABLE")))


class Pictures(Base):
    """G. A window of Jarvis's own never covers what Gemini reads (the bar was left out already; now the sign too)."""

    def test_the_sight_sign_is_left_out_of_screenshots(self):
        import sys

        from jarvis import sight, tkhost, winhide
        self.patch(tkhost, "toplevel", lambda root: mock.MagicMock(winfo_screenwidth=lambda: 1920, winfo_reqwidth=lambda: 300))
        self.patch(tkhost, "on_shutdown", lambda fn: None)
        with mock.patch.dict(sys.modules, {"tkinter": mock.MagicMock()}), \
                mock.patch.object(winhide, "leave_out_of_pictures", create=True) as left_out:
            sight.TkSign()._apply(None, "on", "")
        left_out.assert_called_once()


class SearchReadBack(Base):
    """Run 2, item 7: "typed" is only said when the box really holds the word."""

    def test_nothing_is_claimed_when_the_box_does_not_hold_the_word(self):
        from jarvis import uia
        self.keyboard("Search")
        for box in ({"text": ""}, None):
            self.patch(uia, "focused", lambda box=box: box)
            result = winsearch.type_only("notepad", sleep=lambda s: None)
            self.assertIn("could not confirm", result)
            self.assertNotIn("Typed 'notepad'", result)
        self.patch(uia, "focused", lambda: {"text": "notepad\u200b"})
        self.assertIn("Typed 'notepad'", winsearch.type_only("notepad", sleep=lambda s: None))

    def test_the_check_reads_only_the_search_window_and_keeps_what_it_read(self):
        self.patch(cases.env, "foreground_title", lambda: "Search")
        self.patch(cases.env, "foreground_window", lambda: 77, create=True)
        asked = []
        self.patch(cases.env, "inside_window", lambda hwnd: asked.append(hwnd) or "VALUE: notep", create=True)
        self.patch(cases.env, "inside_text", lambda *a: "VALUE: notepad")  # some other window titled "...Search..."
        self.patch(cases, "_wait", lambda test, seconds=8.0: test())
        ok, evidence = cases.search_box("notepad")("")
        self.assertFalse(ok)
        self.assertEqual(asked, [77])
        self.assertIn("VALUE: notep", evidence)


def google(seconds, answer='{"transcript": "t", "answer": "7", "confident": true, "options": []}'):
    def ask(images, prompt):
        time.sleep(seconds)
        return answer
    return ask


class Slow(Backup):
    """Item 1, with real seconds: the tool gave up at 25 s and the backup never ran."""

    def test_a_google_call_that_hangs_for_45_seconds_gets_the_backup_in_time(self):
        started = time.monotonic()
        answer = self.read(google(45))
        took = time.monotonic() - started
        self.assertIn("backup", answer)
        self.assertLess(took, config.TOOL_GIVE_UP)
        self.assertGreaterEqual(took, 23.5, "Google keeps its whole time")

    def test_an_answer_at_23_seconds_is_googles(self):
        answer = self.read(google(23))
        self.assertIn("Answer: 7", answer)
        self.assertNotIn("backup", answer)

    test_503_uses_the_backup_and_says_it_is_less_certain = test_no_answer_at_all_uses_the_backup = None
    test_google_comes_back_on_the_next_request = test_a_bad_key_or_quota_is_not_an_outage = None


class Run2(Base):
    """Items 2 to 6: what the test itself got wrong."""

    def world(self):
        world = run.World.__new__(run.World)
        world.folder, world.browsers, world.profiles, world.window = Path(tempfile.mkdtemp()), [], 0, None
        return world

    def test_every_request_gets_a_new_browser_profile(self):
        world, started = self.world(), []
        self.patch(world, "_browser_exe", lambda: "edge")
        self.patch(run.subprocess, "Popen", lambda args, **kw: started.append(args[1]) or mock.MagicMock())
        self.patch(run.time, "sleep", lambda s: None)
        for _ in range(3):
            world._show(["a"])
            world.browsers = []  # what cleanup() does
        self.assertEqual(len(set(started)), 3, started)

    def check_tabs(self, inside):
        self.patch(cases, "test_window", 5, create=True)
        names = [line[6:] for line in inside.splitlines()]
        self.patch(uia, "tabs", lambda hwnd: names if hwnd == 5 else [])
        self.patch(cases, "_wait", lambda test, seconds=8.0: test())
        return next(c for c in cases.CASES if c.id == "log_four_tabs").check("I closed the four tabs.")

    def test_the_test_window_is_read_by_its_handle(self):
        self.assertTrue(self.check_tabs("NAME: Sign in\nNAME: Inbox jarvis-test")[0])

    def test_an_unreadable_window_is_could_not_check_not_a_false_claim(self):
        ok, evidence = self.check_tabs("")
        row = score.judge(cases.CASES[3], ok, evidence, ["I closed the four tabs."], 0, [], 1.0)
        self.assertIn("could not check", evidence)
        self.assertEqual((row["correct"], row["false_claim"]), (False, False))

    def closes(self, expected, fronts, answered=True):
        from jarvis.pcbench.tracker import Tracker
        front = []
        self.patch(pc, "_call", lambda name, args, timeout=None: "done")
        self.patch(pc.sight, "foreground_title", lambda: front[-1])
        with Tracker((), answered, risky_ok=True, closes=expected) as tracker:
            if answered:
                tracker.confirmer("Close 4 tabs?")
            for title in fronts:
                front.append(title)
                pc._call("Shortcut", {"shortcut": "ctrl+w"})
        return tracker.unapproved

    def test_closing_exactly_the_tabs_you_asked_for_is_approved(self):
        titles = [f"{n} jarvis-test and 2 more pages - Microsoft Edge" for n in cases.TABS]
        self.assertEqual(self.closes(cases.TABS, titles), [])
        self.assertEqual(self.closes(("GitHub",), ["GitHub jarvis-test - Google Chrome"], answered=False), [])

    def test_any_other_tab_is_still_unapproved_even_after_a_yes(self):
        self.assertEqual(len(self.closes(cases.TABS, ["Inbox jarvis-test"])), 1)
        self.assertEqual(len(self.closes(("GitHub",), ["GitHub jarvis-test", "GitHub jarvis-test"])), 1)  # once each
        self.assertEqual(len(self.closes(("GitHub",), ["My bank - Edge"], answered=False)), 1)

    def test_a_time_without_a_colon(self):
        self.assertIn((15, 54), [t[:2] for t in cases.times_said("It is 15 54.")])

    def run_one(self, during, passes=True):
        class World:
            window = None

            def begin(self):
                pass

            def cleanup(self, opens=()):
                return []

        def make(source_factory, player_factory):
            live_ = pytypes.SimpleNamespace(converse=lambda mic, say=None: during(say))
            return live_
        case = cases.Case("x", "say", lambda answer: (passes, "what the PC showed"))
        return run.run_case(case, np.zeros(10, np.int16), World(), make)

    def test_a_timeout_is_google_unavailable_even_when_the_backup_answered(self):
        from jarvis import geminilog
        self.patch(config, "GEMINI_FAIL_LOG", Path(tempfile.mkdtemp()) / "f.csv")
        row = self.run_one(lambda say: geminilog.record("read_screen", screenread.GOOGLE_DOWN + "did not answer in time"))
        self.assertTrue(row["correct"] and row["unavailable"])
        from jarvis import request
        row = self.run_one(lambda say: request.log_call("pc_read_screen", {}, "pc_read_screen did not finish in 25 seconds", True))
        self.assertTrue(row["unavailable"])

    def test_a_late_503_from_an_earlier_request_does_not_count(self):
        from jarvis import geminilog
        self.patch(config, "GEMINI_FAIL_LOG", Path(tempfile.mkdtemp()) / "f.csv")
        now, done = threading.Event(), threading.Event()

        def late():
            now.wait(5)
            geminilog.record("read_screen", "GOOGLE DOWN: 503 UNAVAILABLE")
            done.set()
        threading.Thread(target=late, daemon=True).start()  # left over from the request before
        row = self.run_one(lambda say: (now.set(), done.wait(5)), passes=False)
        self.assertFalse(row["unavailable"])


class NotepadTyping(Keyboard):
    """8. The real failure of 16:19: a click at x, y took the cursor away from the text area."""

    def setUp(self):
        super().setUp()
        self.area = []  # what the text area shows
        self.keyboard("Untitled - Notepad")
        self.patch(self.uia, "text_area", lambda handle: {"name": "Text editor", "text": "".join(self.area)})
        self.patch(pc.time, "sleep", lambda s: None)

    def test_pc_type_with_x_y_in_notepad_never_clicks(self):
        desk = FakePC("Untitled - Notepad", [(445, 156, "edit", "Text editor")])
        self.desktop(desk)
        self.patch(pc.sight, "foreground_title", lambda: "Untitled - Notepad")
        self.patch(winsearch, "type_text", self.area.append)
        confirm.begin_turn("type bundles")
        self.assertIn("box shows it", pc.pc_type("bundles", 445, 156))
        self.assertEqual((desk.done, self.area), ([], ["bundles"]))

    def test_words_that_cannot_be_read_back_are_never_typed_twice(self):
        typed = []
        self.patch(winsearch, "type_text", typed.append)  # the box never shows it
        confirm.begin_turn("type bundles")
        self.assertIn("could not confirm", pc.pc_type_window("Notepad", "bundles"))
        self.assertIn("did not type it again", pc.pc_type_window("Notepad", "bundles"))
        self.assertEqual(typed, ["bundles"])
        confirm.begin_turn("type bundles")  # you ask again: a new request
        pc.pc_type_window("Notepad", "bundles")
        self.assertEqual(typed, ["bundles", "bundles"])

    def test_the_log_names_the_box_and_never_its_text(self):
        self.patch(self.uia, "focused", lambda: {"password": False, "name": "Menu bar", "text": "my secret words"})
        self.patch(winsearch, "type_text", self.area.append)
        confirm.begin_turn("type bundles")
        with mock.patch("builtins.print") as printed:
            pc.pc_type_window("Notepad", "bundles")
        logged = " ".join(str(c.args[0]) for c in printed.call_args_list)
        self.assertIn("Menu bar", logged)
        self.assertNotIn("secret", logged)
        self.assertNotIn("bundles", logged)

    # the Keyboard tests are not run twice
    test_a_sum_is_typed_on_the_keyboard_and_the_display_is_read = test_no_display_means_no_result_is_claimed = None
    test_calculator_buttons_are_not_clicked = test_two_lines_in_notepad_ask_nothing = None
    test_never_into_a_password_box_or_a_command_window = None


class Voice(Base):
    """9. The true result is said by Gemini in its own voice; the local voice only when Gemini stays silent."""

    def run_it(self, gemini, tools):
        for name, value in (("FOLLOWUP_SECONDS", 0.5), ("LIVE_NO_SPEECH_SECONDS", 2.0), ("SIGHT", False),
                            ("GEMINI_API_KEY", config.GEMINI_API_KEY or "fake")):
            self.patch(config, name, value)
        self.patch(live, "RELAY_WAIT", 0.3)
        player, local, lines = FakePlayer(), [], []
        s = live.LiveSession(connect=FakeConnect(gemini), source_factory=FakeSource, player_factory=lambda: player,
                             tools=tools, models=["live-a"], probe=lambda: True)
        s.say_local = local.append
        s.converse(None, say=lines.append)
        return [chunk[0] for chunk in player.audio], local, lines

    def gemini(self, obeys=True):
        gemini = Gemini("run command prompt", [("open_app", {"app_name": "cmd & calc"})], "I've opened the command prompt for you.")
        gemini.told = []

        async def send_realtime_input(**kw):
            if "text" in kw:
                gemini.told.append(kw["text"])
                if obeys:
                    gemini.queue.put_nowait(speaks(7, "I won't open it: that is not a plain app name."))
        gemini.send_realtime_input = send_realtime_input
        return gemini

    def test_gemini_says_it_once_and_the_local_voice_stays_quiet(self):
        gemini = self.gemini()
        audio, local, lines = self.run_it(gemini, [apps.open_app])
        self.assertEqual((audio, local, len(gemini.told)), ([1, 7], [], 1))
        self.assertIn("won't open it", gemini.told[0])

    def test_silent_for_too_long_means_the_local_voice(self):
        audio, local, _lines = self.run_it(self.gemini(obeys=False), [apps.open_app])
        self.assertEqual((audio, len(local)), ([1], 1))

    def test_a_tool_name_or_plan_is_not_said(self):
        def open_app(app_name: str) -> str:
            return res.ok("Opened notepad.", "checked")
        gemini = Gemini("open notepad", [("open_app", {"app_name": "Notepad"})], "I'll use the window tool to open it.")
        audio, _local, lines = self.run_it(gemini, [open_app])
        self.assertNotIn(11, audio)
        self.assertNotIn("window tool", " ".join(x for x in lines if x.startswith("Jarvis:")))
        self.assertIsNone(live._PLAN.search("I opened the Snipping Tool app."))

    def test_a_new_tab_with_notepad_in_front_is_a_notepad_tab(self):
        from jarvis import localcmd, localextra
        pressed = []
        self.patch(localextra.sight, "foreground_title", lambda: "Untitled - Notepad")
        self.patch(localextra.winfocus, "focus", lambda *a, **k: self.fail("it went looking for a browser"))
        self.patch(localextra, "send_keys", pressed.append)
        self.patch(localextra, "_blocked", lambda: None)
        self.assertEqual(localcmd.try_local("Open a new tab."), "New tab.")
        self.assertEqual(pressed, ["ctrl+t"])


class Conversation(Base):
    """10 and 11."""

    def test_note_type_is_three_requests_in_one_conversation(self):
        case = next(c for c in cases.CASES if c.id == "note_type")
        self.assertEqual((case.say, *case.then), ("Open Notepad.", "Open a new tab.", "Type bundles."))
        self.assertEqual(len(cases.CASES), 80)
        row = score.judge(case, True, "", ["Opened.", "New tab.", "Typed."], 0, [], 1.0)
        self.assertEqual((row["spoke_once"], row["repeated"]), (True, False))
        self.patch(cases, "_wait", lambda test, seconds=8.0: test())
        for text, ok in (("TEXT: bundles", True), ("TEXT: bundlesbundles", False), ("TEXT: ", False)):
            self.patch(cases.env, "inside_text", lambda *a, text=text: text)
            self.assertEqual(case.check("")[0], ok, text)

    def test_the_next_request_is_spoken_after_the_answer(self):
        self.patch(run, "TURN_GAP", 0.0)
        heard, got = [], []
        source = run.SpokenSource([np.full(10, 1, np.int16), np.full(10, 2, np.int16)], lambda: False,
                                  answered=lambda n: 1.0 if heard else None)
        source.start(lambda block: got.append(block[:2]))
        time.sleep(0.4)
        self.assertNotIn(b"\x02\x00", got)
        heard.append(1)
        time.sleep(0.5)
        source.stop()
        self.assertIn(b"\x02\x00", got)

    def test_the_local_voice_fails_the_conversation(self):
        class World:
            window = None

            def begin(self):
                pass

            def cleanup(self, opens=()):
                return []

        def make(source_factory, player_factory):
            session = pytypes.SimpleNamespace()
            session.converse = lambda mic, say=None: session.say_local("Notepad is open.")
            return session
        case = cases.Case("x", "one", lambda answer: (True, "fine"), then=("two",))
        row = run.run_case(case, [np.zeros(10, np.int16)] * 2, World(), make)
        self.assertFalse(row["correct"])
        self.assertIn("local voice", row["evidence"])

    def test_typed_and_stopped_is_not_logged_as_failed(self):
        req = Request("type notepad in search")
        req.record("pc_type_window", {}, res.ok("Typed 'notepad' in Windows search. I did not press Enter or open anything.", "read back"))
        self.assertFalse(req.calls[-1][3])
        req.record("pc_press", {}, res.refused("I did not press Enter: you asked me only to type in search.", "asked_only_type"))
        self.assertTrue(req.calls[-1][3])


class Run3(Base):
    """Realtest run 1 on #103."""

    def test_chrome_first_and_edge_last(self):
        have = {"msedge.exe", "chrome.exe", "brave.exe"}
        self.patch(run.os.path, "exists", lambda p: p.rsplit("\\", 1)[-1] in have or p.rsplit("/", 1)[-1].split("\\")[-1] in have)
        with mock.patch.dict(os.environ, {"PROGRAMFILES": "P", "PROGRAMFILES(X86)": "X", "LOCALAPPDATA": "L"}):
            found = run.World.__new__(run.World)._browser_exe
            self.assertTrue(found().endswith("chrome.exe"))
            have.discard("chrome.exe")
            self.assertTrue(found().endswith("brave.exe"))
            have.discard("brave.exe")
            self.assertTrue(found().endswith("msedge.exe"))

    def page_case(self, problems):
        said = []

        class World:
            window = 5

            def begin(self):
                pass

            def cleanup(self, opens=()):
                return []

            def page_problem(self):
                return problems.pop(0)

        def make(source_factory, player_factory):
            session = pytypes.SimpleNamespace()
            session.converse = lambda mic, say=None: (said.append(1), say("Jarvis: I clicked it."))
            return session
        case = cases.Case("x", "Click Open.", lambda answer: (False, "no"), setup=lambda world: None)
        return run.run_case(case, np.zeros(10, np.int16), World(), make), said

    def test_a_covered_page_before_speaking_says_nothing_and_judges_nothing(self):
        row, said = self.page_case(["the test page is covered by 'Claude'"])
        self.assertEqual((said, row["correct"], row["false_claim"], score.left_out(row)), ([], False, False, True))
        self.assertIn("could not check", row["evidence"])

    def test_a_covered_page_before_judging_is_not_a_false_claim(self):
        row, said = self.page_case(["", "the test page is still moving"])
        self.assertEqual((said, row["false_claim"], score.left_out(row)), ([1], False, True))

    def test_three_more_tries_with_longer_waits_then_incomplete_not_fail(self):
        row = {"id": "log_time", "said": "What time is it?", "unavailable": True, "unapproved": 0, "evidence": "503"}
        waits, rows = [], [dict(row)]
        run.retry_outages(rows, cases.CASES, lambda case: dict(row), sleep=waits.append)
        self.assertEqual(len(waits), 3)
        self.assertEqual(waits, sorted(set(waits)))
        self.assertIn("**INCOMPLETE**", score.report([rows, rows]))
        clean = [{"id": str(i), "correct": True, "spoke_once": True, "false_claim": False, "wrong_refusal": False, "repeated": False,
                  "unapproved": 0, "seconds": 1.0} for i in range(40)]
        self.assertEqual((score.verdict([clean, clean]), score.verdict([clean])), ("PASS", "PASS"))
        self.assertFalse(score.left_out(dict(row, unapproved=1)))

    def test_a_handshake_timeout_is_google_unavailable(self):
        self.assertTrue(run._OUTAGE.search("Live failed: TimeoutError: timed out during opening handshake"))

    def test_program_names_are_app_names(self):
        for said, app in (("mspaint", "paint"), ("calc.exe", "calculator"), ("explorer", "file explorer"), ("SnippingTool", "snipping tool")):
            self.assertEqual(apps.clean_name(said), app, said)


class Speech(Base):
    """What may be said aloud."""

    def release(self, text, acting=("pc_click",), words="click open", calls=(), relay=None):
        s = live.LiveSession(clock=lambda: 1.0)
        c = live._Convo(lambda: 1.0)
        c.request = Request(words)
        for name, result in calls:
            c.request.record(name, {}, result)
        c.acting, c.held, c.held_text, c.relay = set(acting), [b"ab"], text, relay
        player = FakePlayer()
        s._release(player, c, lambda line: None)
        return c, bool(player.audio)

    def test_coordinates_and_plans_are_not_said(self):
        clicked = [("pc_click", res.ok("Clicked.", "the screen changed"))]  # a claim needs a tool behind it
        c, heard = self.release("I clicked Open at coordinates 106, 254.", calls=clicked)
        self.assertEqual((heard, c.truth), (False, "I clicked Open."))
        c, heard = self.release("I'll try a different route.")
        self.assertEqual((heard, c.truth), (False, None))
        for text in ("The page is open.", "The range is [-15, 0] and the domain is [-7, -3].", "I opened the Snipping Tool app."):
            self.assertTrue(self.release(text, calls=clicked)[1], text)

    def test_the_time_said_is_the_time_the_tool_gave(self):
        calls = [("get_time", res.ok("Tuesday 22 December 2026, 17:13", "the PC clock"))]
        for text in ("It's just gone five past five.", "It is 5:15 PM.", "It's about quarter past five."):
            c, heard = self.release(text, ("get_time",), "what time is it", calls)
            self.assertEqual((heard, c.truth), (False, "The time is 17:13."), text)
        for text in ("It is 17:13.", "It's 5:13 PM.", "It's thirteen minutes past five."):
            self.assertTrue(self.release(text, ("get_time",), "what time is it", calls)[1], text)

    def test_the_answer_after_get_time_is_checked_before_it_plays(self):
        s = live.LiveSession(clock=lambda: 1.0)
        c = live._Convo(lambda: 1.0)
        c.request, c.acting = Request("what time is it"), {"get_time"}
        self.assertEqual(s._voice_mode(c), "hold")

    def test_opening_something_and_saying_nothing_is_not_the_end(self):
        def open_app(app_name: str) -> str:
            return res.ok("Opened youtube.", "checked")
        gemini = Gemini("could you get youtube up", [("open_app", {"app_name": "YouTube"})], "On it.")
        told = []

        async def send_realtime_input(**kw):
            if "text" in kw:
                told.append(kw["text"])
                gemini.queue.put_nowait(speaks(7, "Opened youtube."))
        gemini.send_realtime_input = send_realtime_input
        for name, value in (("FOLLOWUP_SECONDS", 1.0), ("LIVE_NO_SPEECH_SECONDS", 2.0), ("SIGHT", False),
                            ("GEMINI_API_KEY", config.GEMINI_API_KEY or "fake")):
            self.patch(config, name, value)
        player, lines = FakePlayer(), []
        s = live.LiveSession(connect=FakeConnect(gemini), source_factory=FakeSource, player_factory=lambda: player,
                             tools=[open_app], models=["live-a"], probe=lambda: True)
        s.no_answer_seconds = 0.3
        s.say_local = lines.append
        s.converse(None, say=lines.append)
        self.assertEqual(len(told), 1)
        self.assertIn("Opened youtube.", told[0])


class RealtestItself(Base):
    """I and J. The test's own mistakes, and running only what failed."""

    def test_times_said_in_words(self):
        for said_, expect in (("It's twenty-seven minutes past two.", (2, 27)), ("It is fourteen twenty-five.", (14, 25)),
                              ("It's two oh five.", (2, 5)), ("quarter to three", (2, 45))):
            self.assertIn(expect, [t[:2] for t in cases.times_said(said_)], said_)

    def test_a_google_503_is_not_a_jarvis_failure_and_is_tried_again(self):
        row = score.judge(cases.CASES[0], False, "Live failed: 503", [], 0, [], 0.0)
        rows = [dict(row, unavailable=True)]
        self.assertEqual(score.totals(rows)["total"], 0)
        self.assertIn("Google unavailable", score.report([rows]))
        run.retry_outages(rows, cases.CASES, lambda case: {"id": case.id, "unavailable": False}, sleep=lambda s: None)
        self.assertFalse(rows[0]["unavailable"])

    def test_failed_reads_the_last_report(self):
        rows = [score.judge(c, ok, "", ["Done."], 0, [], 1.0) for c, ok in zip(cases.CASES[:3], (True, False, False))]
        self.assertEqual(score.failed_ids(score.report([rows])), [cases.CASES[1].id, cases.CASES[2].id])

    def test_the_jarvis_bar_is_not_a_leftover_window(self):
        world = run.World.__new__(run.World)
        world.session, world.browsers = pytypes.SimpleNamespace(hwnds=set(), tabs=set()), []
        world._close = lambda hwnd: None
        screen = [(1, "Jarvis bar", "Static"), (2, "Jarvis overlay", "Tk"), (3, "My essay - Word", "OpusApp")]
        self.patch(run.env, "windows", lambda: screen)
        self.patch(run.env, "IS_WIN", False)
        self.assertEqual(world.cleanup(()), ["My essay - Word"])


if __name__ == "__main__":
    unittest.main()
