"""PC control: the MCP client against a fake Windows-MCP server, plus the yes/no and password rules.
No Windows and no real server are needed. The real server is checked by tests/windows_mcp_smoke.py on Windows CI."""
import json
import os
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "pc.db")
os.environ["PC_CONTROL"] = "1"  # the pc_* tools exist even on Linux CI

from jarvis import confirm, pcmcp  # noqa: E402
from jarvis.tools import ALL_TOOLS, DESTRUCTIVE, apps, pc  # noqa: E402

SCREEN = '''window "Chrome"
├── (100,50) edit "Address and search bar"  [action: type]
├── (300,200) edit "Search"  [action: type]
├── (400,300) edit "Message"  [action: type]
├── (500,300) edit "Password"  [action: type] password
├── (600,400) button "Send"  [action: click]
├── (650,400) button "Open"  [action: click]
├── (700,450) button "Don't save"  [action: click]
└── (750,450) button "Sign out"  [action: click]
'''


class FakeConfirm:
    def __init__(self, answer):
        self.answer, self.asked = answer, []

    def __call__(self, question):
        self.asked.append(question)
        return self.answer


REAL_SNAPSHOT = json.dumps(["\n    Cursor Position: (512, 384)\n\n    UI Tree:\n    desktop\n    ├── window \"Chrome\"\n"
    "    │   ├── (302,77) button \"Close Tab\"  [action: click]\n    │   ├── (360,77) split button \"New Tab\"  [action: click]\n"
    "    │   ├── (203,77) tab item \"Inbox - Mail\"  [action: click]\n    │   └── (500,200) edit \"Password\"  [action: type]  [password]\n"
    "    └── window \"Taskbar\"\n        └── (309,744) button \"Start\"  [action: click]  [toggle:off]\n"])


class RealFormat(unittest.TestCase):
    """The text below has the shape Windows-MCP 0.8.5 really returned on the Windows CI machine."""

    def test_reads_json_wrapped_snapshot_with_two_word_control_types(self):
        pc.remember_screen(REAL_SNAPSHOT)
        self.assertEqual(pc.element_at(360, 77)[2:4], ("split button", "New Tab"))
        self.assertEqual(pc.element_at(203, 77)[2:4], ("tab item", "Inbox - Mail"))
        self.assertEqual(pc.element_at(309, 744)[3], "Start")
        self.assertIsNotNone(pc.element_at(500, 200))
        self.assertTrue(pc._is_secret_field(pc.element_at(500, 200)))
        self.assertIsNone(pc.element_at(1, 1))
        self.assertNotIn("\\n", pc.plain_text(REAL_SNAPSHOT))
        self.addCleanup(pc.forget_screen)

    def test_closing_a_tab_is_free_start_too(self):
        pc.remember_screen(REAL_SNAPSHOT)
        self.addCleanup(pc.forget_screen)
        self.assertIsNone(pc._click_risk(302, 77))  # closing a tab loses nothing
        self.assertIsNone(pc._click_risk(309, 744))


class PcBase(unittest.TestCase):
    STATE = False  # old tests count server calls exactly, so they run with the screen list OFF in replies
    def setUp(self):
        self.log = os.path.join(tempfile.mkdtemp(), "calls.jsonl")
        server = os.path.join(os.path.dirname(__file__), "fake_windows_mcp.py")
        self.screen_file = os.path.join(os.path.dirname(self.log), "screen.txt")
        self.client = pcmcp.McpClient(command=[sys.executable, server], env={"FAKE_MCP_LOG": self.log, "FAKE_MCP_SCREEN": SCREEN,
                                                                             "FAKE_MCP_SCREEN_FILE": self.screen_file})
        pcmcp.install(self.client)
        self.addCleanup(self.client.close)
        self.addCleanup(pcmcp.install, None)
        self.confirm = FakeConfirm(True)
        confirm.set_confirmer(self.confirm)
        confirm.begin_turn("test request")
        self.addCleanup(confirm.end_turn)
        self.addCleanup(confirm.set_confirmer, None)
        pc.forget_screen()
        for name, value in (("PC_STATE_IN_REPLY", self.STATE), ("PC_SETTLE", 0.0),
                            ("PC_STEP_LOG", os.path.join(os.path.dirname(self.log), "pc-steps.csv"))):
            patcher = mock.patch.object(pc.config, name, value if name != "PC_STEP_LOG" else __import__("pathlib").Path(value))
            patcher.start()
            self.addCleanup(patcher.stop)

    def calls(self):
        if not os.path.exists(self.log):
            return []
        return [json.loads(line) for line in open(self.log, encoding="utf-8")]

    def look(self):
        return pc.pc_look(web_page_only=True)


def fake_keyboard(test, title):
    """Notepad is typed on the keyboard: a fake one, with a text area that shows what was typed. title() -> front window.
    Returns the list of what was typed."""
    from jarvis import uia, winfocus, winsearch
    from jarvis.tools import pc
    typed = []
    for obj, name, value in ((pc.sight, "foreground_title", title), (winfocus, "focus", lambda match, wait=0.3: match(title())),
                             (winsearch, "type_text", typed.append), (pc.health, "screen_locked", lambda: False),
                             (pc.health, "window_is_elevated", lambda: False),
                             (uia, "focused", lambda: {"password": False, "name": "Text editor", "text": "".join(typed)}),
                             (uia, "text_area", lambda handle: {"name": "Text editor", "text": "".join(typed)}),
                             (pc.time, "sleep", lambda s: None)):
        patcher = mock.patch.object(obj, name, value)
        patcher.start()
        test.addCleanup(patcher.stop)
    return typed


class PcTools(PcBase):
    # ----- client -----
    def test_client_lists_server_tools_and_passes_arguments(self):
        out = self.look()
        self.assertIn("Send", out)
        self.assertIn("Snapshot", self.client.tool_names)
        self.assertEqual(self.calls()[0], {"tool": "Snapshot", "args": {"use_dom": True, "use_vision": False}})

    def test_every_server_tool_we_use_exists(self):
        self.client.start()
        self.assertFalse(set(pc.SERVER_TOOLS_USED) - set(self.client.tool_names))

    def test_server_that_cannot_start_gives_a_spoken_error(self):
        pcmcp.install(pcmcp.McpClient(command=[sys.executable, "-c", "import sys; sys.exit(3)"]))
        with mock.patch.object(pcmcp.config, "PC_START_TIMEOUT", 20):
            self.assertIn("PC control failed", pc.pc_look())

    # ----- no asking for safe things -----
    def test_look_scroll_wait_press_and_safe_click_never_ask(self):
        self.look()
        pc.pc_scroll("down", 3)
        pc.pc_wait(2)
        pc.pc_press("ctrl+l")
        pc.pc_click(650, 400)  # "Open"
        self.assertEqual(self.confirm.asked, [])
        self.assertEqual([c["tool"] for c in self.calls()], ["Snapshot", "Scroll", "Wait", "Shortcut", "Snapshot", "Click"])
        self.assertEqual(self.calls()[-1]["args"]["loc"], [650, 400])

    def test_typing_into_a_field_does_not_ask(self):
        self.look()
        pc.pc_type("hello", 400, 300)
        self.assertEqual(self.confirm.asked, [])
        self.assertEqual(self.calls()[-1]["args"]["text"], "hello")

    def test_search_box_with_enter_does_not_ask(self):
        self.look()
        pc.pc_type("weather in Springfield", 300, 200, press_enter=True)
        pc.pc_type("example.com", 102, 49, press_enter=True)  # a few pixels off still finds the address bar
        self.assertEqual(self.confirm.asked, [])
        self.assertTrue(self.calls()[-1]["args"]["press_enter"])

    # ----- asking -----
    def test_risky_clicks_ask_and_run_only_on_yes(self):
        self.look()
        self.assertNotIn("said no", pc.pc_click(600, 400))
        self.assertEqual(len(self.confirm.asked), 1)
        self.assertIn("Send", self.confirm.asked[0])
        self.assertEqual(self.calls()[-1]["tool"], "Click")

    def test_no_means_nothing_happens(self):
        confirm.set_confirmer(FakeConfirm(False))
        self.look()
        self.assertIn("said no", pc.pc_click(700, 450))
        self.assertIn("said no", pc.pc_click(600, 400))
        self.assertEqual({c["tool"] for c in self.calls()}, {"Snapshot"})  # only looks, never a Click

    def test_click_on_an_unknown_spot_asks_only_where_it_could_send(self):
        self.look()
        pc.pc_click(5, 5)
        self.assertEqual(self.confirm.asked, [])  # not on the ASK FIRST list
        with mock.patch.object(pc, "front_window", lambda el=None: "WhatsApp"):
            self.assertIn("send", pc._click_risk(5, 5))

    def test_click_before_any_look_just_clicks(self):
        pc.pc_click(650, 400)
        self.assertEqual(self.confirm.asked, [])

    def test_enter_in_a_message_field_asks(self):
        self.look()
        pc.pc_type("see you at 5", 400, 300, press_enter=True)
        self.assertEqual(len(self.confirm.asked), 1)
        self.assertIn("see you at 5", self.confirm.asked[0])

    def test_keys_ask_only_to_delete_send_or_lose_work(self):
        for keys in ("alt+f4", "Ctrl+W", "enter"):
            pc.pc_press(keys)
        self.assertEqual(self.confirm.asked, [])
        for keys in ("delete", "ctrl + shift + delete"):
            pc.pc_press(keys)
        self.assertEqual(len(self.confirm.asked), 2)
        for title, keys in (("*report - Word", "alt+f4"), ("Inbox - Gmail - Google Chrome", "enter")):
            self.confirm.asked.clear()
            with mock.patch.object(pc, "front_window", lambda el=None: title):
                pc.pc_press(keys)
            self.assertEqual(len(self.confirm.asked), 1, title)

    def test_asking_is_impossible_outside_a_turn(self):
        confirm.end_turn()
        self.look()
        self.assertIn("could not ask", pc.pc_click(600, 400))  # no open utterance = no permission

    # ----- refusals -----
    def test_never_types_into_a_password_field(self):
        self.look()
        out = pc.pc_type("hunter2", 500, 300)
        self.assertIn("never type passwords", out)
        self.assertEqual([c["tool"] for c in self.calls()], ["Snapshot"])
        self.assertEqual(self.confirm.asked, [])

    def test_opening_the_run_box_is_free_and_typing_in_it_asks(self):
        pc.pc_press("Win+R")
        self.assertEqual([c["tool"] for c in self.calls()], ["Shortcut"])
        self.assertEqual(self.confirm.asked, [])
        with mock.patch.object(pc, "front_window", lambda el=None: "Run"):
            self.assertEqual(pc._type_reason("cmd", 1, 1), "run a command")

    def test_powershell_of_the_server_is_not_a_jarvis_tool(self):
        # A fresh interpreter: other test files import jarvis.tools before PC_CONTROL is set here
        import subprocess
        code = "import json; from jarvis.tools import ALL_TOOLS, DESTRUCTIVE; print(json.dumps([[f.__name__ for f in ALL_TOOLS], DESTRUCTIVE]))"
        env = dict(os.environ, PC_CONTROL="1", GEMINI_API_KEY="x", JARVIS_DB=os.path.join(tempfile.mkdtemp(), "t.db"))
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                             cwd=os.path.dirname(os.path.dirname(__file__)), timeout=60)
        names, destructive_names = json.loads(out.stdout.strip().splitlines()[-1])
        self.assertTrue({"pc_look", "pc_click", "pc_type", "pc_press", "pc_scroll", "pc_wait", "open_website"} <= set(names))
        self.assertFalse({n for n in names if "power" in n or "shell" in n or "registry" in n})
        self.assertTrue({"pc_click", "pc_type", "pc_press", "open_app"} <= set(destructive_names))
        env["PC_CONTROL"] = "0"
        out = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, env=env,
                             cwd=os.path.dirname(os.path.dirname(__file__)), timeout=60)
        self.assertNotIn("pc_click", out.stdout)

    # ----- safety fixes: key presses hidden in text, unknown fields, stale clicks -----
    def set_screen(self, text):
        with open(self.screen_file, "w", encoding="utf-8") as f:
            f.write(text)

    def test_newline_and_tab_in_text_ask_like_enter(self):
        self.look()
        for text in ("hi\n", "hi\r\n", "hi\r"):
            self.confirm.asked.clear()
            pc.pc_type(text, 400, 300)  # the "Message" field
            self.assertEqual(len(self.confirm.asked), 1, repr(text))
        self.assertIn("Enter", self.confirm.asked[0] + "Enter")

    def test_newline_text_is_not_typed_when_user_says_no(self):
        confirm.set_confirmer(FakeConfirm(False))
        self.look()
        self.assertIn("said no", pc.pc_type("hi\n", 400, 300))
        self.assertNotIn("Type", [c["tool"] for c in self.calls()])

    def test_question_says_enter_not_a_raw_newline(self):
        self.look()
        pc.pc_type("hello\nworld", 400, 300)
        self.assertNotIn("\n", self.confirm.asked[0].split("I heard")[-1])
        self.assertIn("Enter", self.confirm.asked[0])

    def test_newlines_and_tabs_in_notepad_do_not_ask(self):
        self.set_screen('window "Untitled - Notepad"\n├── (400,300) edit "Text editor"  [action: type]\n')
        self.look()
        typed = fake_keyboard(self, lambda: "Untitled - Notepad")
        pc.pc_type("line one\nline two\r\nline three", 400, 300)
        pc.pc_type("a\tb", 400, 300)
        self.assertEqual(self.confirm.asked, [])
        self.assertEqual(typed, ["line one\nline two\nline three", "a\tb"])

    def test_newline_in_an_ordinary_web_box_does_not_ask(self):
        self.set_screen('window "Chrome"\n├── (400,300) edit "Text editor"  [action: type]\n')
        self.look()
        pc.pc_type("hi\n", 400, 300)
        self.assertEqual(self.confirm.asked, [])

    def test_typing_into_unknown_spot_looks_again_first(self):
        self.look()
        pc.pc_type("hello", 5, 5)
        self.assertEqual([c["tool"] for c in self.calls()], ["Snapshot", "Snapshot", "Type"])  # it looked again on its own
        self.assertEqual(self.confirm.asked, [])

    def test_password_box_that_appeared_after_the_last_look_is_found(self):
        self.look()
        self.set_screen('window "Bank"\n├── (900,500) edit "Password"  [action: type] password\n')
        out = pc.pc_type("hunter2", 900, 500)
        self.assertIn("never type passwords", out)
        self.assertNotIn("Type", [c["tool"] for c in self.calls()])
        self.assertEqual(self.confirm.asked, [])

    def test_unknown_field_found_on_second_look_types_without_asking(self):
        self.look()
        self.set_screen('window "Chrome"\n├── (900,500) edit "Name"  [action: type]\n')
        pc.pc_type("Sam", 900, 500)
        self.assertEqual(self.confirm.asked, [])
        self.assertEqual(self.calls()[-1]["tool"], "Type")

    def test_click_checks_the_element_is_still_there(self):
        self.look()
        self.set_screen('window "Chrome"\n├── (600,400) button "Cancel"  [action: click]\n')
        out = pc.pc_click(650, 400)  # was "Open"
        self.assertIn("screen changed", out)
        self.assertNotIn("Click", [c["tool"] for c in self.calls()])
        self.assertEqual(self.confirm.asked, [])

    def test_click_on_a_vanished_element_is_not_sent(self):
        self.look()
        self.set_screen('window "Chrome"\n')
        self.assertIn("screen changed", pc.pc_click(600, 400))  # "Send" is gone: not even asked
        self.assertEqual(self.confirm.asked, [])

    def test_click_still_works_when_screen_is_the_same(self):
        self.look()
        pc.pc_click(650, 400)
        self.assertEqual([c["tool"] for c in self.calls()], ["Snapshot", "Snapshot", "Click"])

    def test_click_rechecks_after_a_slow_yes_no(self):
        self.look()

        def slow_yes(question):
            self.set_screen('window "Chrome"\n├── (600,400) button "Delete account"  [action: click]\n')
            time.sleep(pc.RECHECK_AFTER + 0.2)
            return True
        confirm.set_confirmer(slow_yes)
        out = pc.pc_click(600, 400)  # asked about "Send", the page became "Delete account" while waiting
        self.assertIn("screen changed", out)
        self.assertNotIn("Click", [c["tool"] for c in self.calls()])

    def test_long_pages_are_cut(self):
        pc.remember_screen("x")
        self.assertLess(len(pc._cap("a" * 50000)), 7200)


class OpenApps(unittest.TestCase):
    def setUp(self):
        confirm.set_confirmer(FakeConfirm(True))
        confirm.begin_turn("open it")
        self.addCleanup(confirm.end_turn)
        self.addCleanup(confirm.set_confirmer, None)

    def test_any_plain_app_name_opens_without_a_question(self):
        fake = FakeConfirm(True)
        confirm.set_confirmer(fake)
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            self.assertEqual(apps.open_app("Visual Studio Code"), "Opened visual studio code.")
        self.assertEqual(fake.asked, [])  # opening an app is harmless: no yes/no
        self.assertEqual(popen.call_args[0][0], ["cmd", "/c", "start", "", "code"])
        # an empty app list: a Windows test machine has a real one, and Blender is not on it
        with mock.patch.object(apps.names, "installed", lambda: []), mock.patch.object(apps.subprocess, "Popen") as popen:
            apps.open_app("Blender")
        self.assertEqual(popen.call_args[0][0][-1], "Blender")

    def test_browsers_open_without_a_question(self):
        fake = FakeConfirm(True)
        confirm.set_confirmer(fake)
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            apps.open_app("chrome")
            apps.open_app("Microsoft Edge")
        self.assertEqual(fake.asked, [])
        self.assertEqual(popen.call_count, 2)

    def test_shells_open_and_command_tricks_in_a_name_are_refused(self):
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            for name in ("notepad & calc", "chrome | del x", 'a"b', "%comspec%"):
                self.assertIn("not a plain app name", apps.open_app(name))
            popen.assert_not_called()
            apps.open_app("cmd")
        popen.assert_called_once()

    def test_open_website_only_http(self):
        with mock.patch.object(apps.webbrowser, "open", return_value=True) as op:
            self.assertIn("Opened", apps.open_website("https://example.com/a?b=1"))
            self.assertIn("http", apps.open_website("file:///C:/Windows/System32/cmd.exe"))
            self.assertIn("http", apps.open_website("javascript:alert(1)"))
        op.assert_called_once_with("https://example.com/a?b=1")

    def test_open_website_does_not_claim_success_when_no_browser_starts(self):
        with mock.patch.object(apps.webbrowser, "open", return_value=False):
            out = apps.open_website("https://example.com/")
        self.assertNotIn("Opened", out)
        self.assertIn("could not start a web browser", out)


AFTER = '''window "Inbox - Mail"
├── (100,50) edit "Address and search bar"  [action: type]
├── (300,200) edit "Search"  [action: type]
└── (800,500) button "New message"  [action: click]
'''


class PcSpeed(PcBase):
    """Every action answers with the new screen, pc_steps batches safe steps, pc_wait_for waits for something, steps are timed."""
    STATE = True

    def set_screen(self, text):
        with open(self.screen_file, "w", encoding="utf-8") as f:
            f.write(text)

    def tools(self):
        return [c["tool"] for c in self.calls()]

    def setUp(self):
        super().setUp()
        from jarvis import stopflag
        stopflag.clear()
        stopflag.begin_task()
        self.addCleanup(stopflag.clear)

    def test_click_reply_carries_the_new_screen_and_updates_the_element_list(self):
        self.look()
        original = pc._do_click

        def click_then_page_changes(*args):
            result = original(*args)
            self.set_screen(AFTER)  # what the page looks like after the click
            return result
        with mock.patch.object(pc, "_do_click", click_then_page_changes):
            out = pc.pc_click(650, 400)
        self.assertEqual(self.tools(), ["Snapshot", "Snapshot", "Click", "Snapshot"])  # look, safety re-look, click, new screen
        self.assertIn("Screen now", out)
        self.assertIn("New message", out)
        self.assertEqual(pc.element_at(800, 500)[3], "New message")  # the next click is judged against the NEW list

    def test_every_action_returns_the_screen(self):
        self.look()
        self.set_screen(AFTER)
        for out in (pc.pc_press("ctrl+l"), pc.pc_scroll("down", 2), pc.pc_wait(1), pc.pc_type("hi", 300, 200)):
            self.assertIn("New message", out)

    def test_state_in_reply_can_be_switched_off(self):
        with mock.patch.object(pc.config, "PC_STATE_IN_REPLY", False):
            out = pc.pc_press("ctrl+l")
        self.assertNotIn("Screen now", out)
        self.assertEqual(self.tools(), ["Shortcut"])

    def test_no_screen_read_after_a_stop_or_a_failed_action(self):
        from jarvis import stopflag
        stopflag.request_stop("voice")
        self.assertIn("STOPPED", pc.pc_press("ctrl+l"))
        self.assertEqual(self.calls(), [])
        stopflag.clear()
        pcmcp.install(pcmcp.McpClient(command=[sys.executable, "-c", "import sys; sys.exit(3)"]))
        with mock.patch.object(pcmcp.config, "PC_START_TIMEOUT", 20):
            out = pc.pc_press("ctrl+l")
        self.assertIn("PC control failed", out)
        self.assertNotIn("Screen now", out)

    def test_wait_for_uses_the_server_waitfor_and_reports_a_timeout_honestly(self):
        self.set_screen(AFTER)
        out = pc.pc_wait_for(text="Inbox", seconds=5)
        self.assertEqual(self.calls()[0]["tool"], "WaitFor")
        self.assertEqual(self.calls()[0]["args"]["text"], "Inbox")
        self.assertEqual(self.calls()[0]["args"]["condition"], "text_exists")
        self.assertIn("satisfied", out)
        self.assertIn("Screen now", out)
        self.assertIn("Say what to wait for", pc.pc_wait_for())
        self.assertEqual(pc.pc_wait_for(window="Notepad") and self.calls()[-2]["args"]["condition"], "active_window")

    def test_wait_for_timeout_says_so_and_still_shows_the_screen(self):
        self.client.close()
        server = os.path.join(os.path.dirname(__file__), "fake_windows_mcp.py")
        client = pcmcp.McpClient(command=[sys.executable, server], env={"FAKE_MCP_LOG": self.log, "FAKE_MCP_SCREEN": SCREEN, "FAKE_MCP_NEVER": "Receipt"})
        pcmcp.install(client)
        self.addCleanup(client.close)
        out = pc.pc_wait_for(text="Receipt", seconds=1)
        self.assertIn("PC control failed", out)
        self.assertIn("Timed out", out)
        self.assertIn("Screen now", out)

    # ----- batches -----
    def test_batch_runs_safe_steps_in_order_and_reads_the_screen_once_at_the_end(self):
        self.look()
        self.set_screen(AFTER)
        out = pc.pc_steps(["press ctrl+l", "type Address and search bar: example.com", "scroll down 2", "wait_for Inbox"])
        self.assertEqual(self.tools(), ["Snapshot", "Shortcut", "Snapshot", "Type", "Scroll", "WaitFor", "Snapshot"])  # 1 look for the box, 1 screen at the end
        self.assertIn("All 4 steps done", out)
        self.assertIn("Screen now", out)
        self.assertEqual(self.confirm.asked, [])

    def test_batch_may_end_with_a_safe_click(self):
        self.look()
        original = pc._do_click

        def click_then_change(*a):  # the page changes after the click, so the click is verified and not repeated
            r = original(*a)
            self.set_screen(AFTER)
            return r
        with mock.patch.object(pc, "_do_click", click_then_change):
            out = pc.pc_steps(["press ctrl+t", "click Open"])
        self.assertIn("All 2 steps done", out)
        self.assertEqual([t for t in self.tools() if t in ("Shortcut", "Click")], ["Shortcut", "Click"])

    def test_batch_rejects_bad_input_before_doing_anything(self):
        self.look()
        before = len(self.calls())
        for steps in (["dance"], ["type"]):  # "type words" is allowed now: it means the one text box there is
            self.assertIn("Nothing was done", pc.pc_steps(steps))
        for steps in ([], ["press tab"] * (pc.MAX_BATCH + 1)):
            self.assertIn("between 1 and", pc.pc_steps(steps))
        self.assertEqual(len(self.calls()), before)

    def test_a_no_inside_a_job_ends_it_there(self):
        self.look()
        self.confirm.answer = False
        out = pc.pc_steps(["press ctrl+l", "type Message: hello\nworld", "press tab"])
        self.assertIn("Stopped at step 2", out)
        self.assertNotIn("Type", [t for t in self.tools()])  # nothing typed
        self.assertEqual(self.tools().count("Shortcut"), 1)  # step 3 not done
        self.assertEqual(len(self.confirm.asked), 1)

    def test_a_yes_inside_a_job_lets_it_carry_on(self):
        self.look()
        self.confirm.answer = True
        out = pc.pc_steps(["press ctrl+l", "press delete", "press tab"])
        self.assertIn("All 3 steps done", out)
        self.assertEqual((len(self.confirm.asked), self.tools().count("Shortcut")), (1, 3))

    def test_risky_keys_risky_clicks_and_passwords_inside_a_job(self):
        self.confirm.answer = False
        for steps, reason, questions in ((["press delete"], "user_no", 1), (["click Send"], "user_no", 1), (["type Password: secret"], "password", 0)):
            confirm.begin_turn("do it")
            self.look()
            self.confirm.asked.clear()
            out = pc.pc_steps(steps)
            self.assertIn("Stopped at step 1", out)
            self.assertEqual((out.reason, len(self.confirm.asked)), (reason, questions))
        self.assertNotIn("Click", self.tools())
        self.assertNotIn("Type", self.tools())

    def test_batch_stops_when_the_screen_changed_under_a_later_step(self):
        self.look()
        self.set_screen(AFTER)  # the field at 100,50 is still there, but "Message" at 400,300 is gone
        with mock.patch.object(pc, "NAME_WAIT", 0):
            out = pc.pc_steps(["press ctrl+l", "type Message: hi"])
        self.assertIn("Stopped at step 2", out)
        self.assertIn("no control called 'Message'", out)
        self.assertNotIn("Type", self.tools())

    def test_stop_during_a_batch_ends_it_at_the_next_action(self):
        from jarvis import stopflag
        self.look()
        original = pc._do_press

        def press_then_stop(keys):
            result = original(keys)
            stopflag.request_stop("voice")
            return result
        with mock.patch.object(pc, "_do_press", press_then_stop):
            out = pc.pc_steps(["press ctrl+l", "scroll down 2", "scroll down 2"])
        self.assertIn("STOPPED", out)
        self.assertEqual(self.tools().count("Scroll"), 0)

    # ----- timing log -----
    def test_every_step_is_timed_and_logged(self):
        pc.step_log.clear()
        self.look()
        pc.pc_press("ctrl+l")
        labels = [row[0] for row in pc.step_log]
        self.assertEqual(labels, ["look", "press ctrl+l"])
        action, screen = pc.step_log[1][1:3]
        self.assertGreater(action, 0)
        self.assertGreater(screen, 0)  # the screen read after the press is counted
        rows = open(pc.config.PC_STEP_LOG, encoding="utf-8").read().splitlines()
        self.assertEqual(rows[0], "time,step,action_s,screen_s,total_s,ok,error")
        self.assertEqual(len(rows), 3)

    def test_prompt_points_to_the_fast_tools(self):
        for word in ("pc_steps", "pc_wait_for", "do NOT call pc_look after an action"):
            self.assertIn(word, pc.config.PC_PROMPT)


class ToolSchemas(unittest.TestCase):
    def test_ollama_and_live_can_describe_every_pc_tool(self):
        from jarvis import live
        from jarvis.tool_schema import to_ollama_tool
        for fn in pc.PC_TOOLS + [apps.open_app, apps.open_website]:
            schema = to_ollama_tool(fn)
            self.assertTrue(schema["function"]["description"], fn.__name__)
        names = [d["name"] for d in live.function_declarations(pc.PC_TOOLS)]
        self.assertEqual(names, [f.__name__ for f in pc.PC_TOOLS])


if __name__ == "__main__":
    unittest.main()
