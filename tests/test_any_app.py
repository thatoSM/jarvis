"""PC control in any app, honestly: whole jobs across apps, controls found by how they look, settings in any words, and no false "done"."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import conversation  # noqa: F401  (fake SDK and sound library first)
from PIL import Image

from jarvis import confirm, control, fans, fastpc, fileguard, gamemode, intent, seeit, sight, winapi, winfocus
from jarvis import result as res
from jarvis.tools import apps, pc
from tests.test_window_read import Base, Window

FIND = seeit.find


class Jobs(Base):
    def test_one_job_goes_through_several_apps(self):
        app = self.app(Window("Zorp Studio", [(10, 10, "button", "Export"), (10, 30, "button", "Home"), (10, 50, "button", "Menu")]))
        app.windows["Quill"] = [(200, 10, "button", "Import"), (200, 30, "button", "Export"), (200, 50, "button", "Menu")]
        app.on_click["Export"] = lambda: None
        went = []

        def focus(match, wait=0.3):
            app.front = next((t for t in app.windows if match(t)), app.front)
            went.append(app.front)
            return match(app.front)
        with mock.patch.object(winfocus, "focus", focus):
            reply = pc.aimed(pc.pc_steps)(["click Export", "in Quill", "click Import"], target="Zorp Studio")
        self.assertIn("All 3 steps done", reply)
        self.assertEqual((app.clicked, app.front), (["Export", "Import"], "Quill"))
        self.assertEqual(pc.aim(), "")

    def test_a_window_that_is_not_there_ends_the_job_with_the_truth(self):
        app = self.app(Window("Zorp Studio", [(10, 10, "button", "Export"), (10, 30, "button", "Home"), (10, 50, "button", "Menu")]))
        with mock.patch.object(winfocus, "focus", lambda match, wait=0.3: match(app.front)):
            reply = pc.aimed(pc.pc_steps)(["click Export", "in Quill", "click Home"], target="Zorp Studio")
        self.assertEqual((reply.status, app.clicked), (res.PARTIAL, ["Export"]))

    def test_words_that_did_not_arrive_end_the_job_before_enter(self):
        self.app(Window("Zorp Studio", [(10, 10, "edit", "Name"), (10, 30, "button", "Home"), (10, 50, "button", "Menu")]))
        with mock.patch.object(pc, "_do_type", lambda *a: res.unconfirmed("the box shows something else", "not_read_back")), \
                mock.patch.object(pc, "_do_press") as press:
            reply = pc.aimed(pc.pc_steps)(["type Name: trip", "press enter"], target="Zorp Studio")
        press.assert_not_called()
        self.assertTrue(res.bad(reply))


class ByEye(Base):
    """An app that lists nothing for Windows: the control is found in a picture and judged by the same rules."""

    def setUp(self):
        super().setUp()
        self.window = self.app(Window("Canvas Game Maker", [(1, 1, "button", "Minimize"), (2, 1, "button", "Maximize"), (3, 1, "button", "Close")]))
        self.sent, self.colour = [], "white"
        for thing, name, value in ((pc, "_call", lambda tool, args, timeout=None: self.sent.append((tool, args.get("loc"))) or res.ok("done", "sent")),
                                   (fastpc, "front_box", lambda: (100, 100, 1100, 600)), (seeit, "grab", lambda box: Image.new("RGB", (48, 48), self.colour)),
                                   (sight, "picture_block", lambda title, elements=(): None)):
            patch = mock.patch.object(thing, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def answer(self, **data):
        reply = json.dumps({"found": True, "box_2d": [400, 400, 600, 600], "label": "", "does": "", "password": False} | data)
        patch = mock.patch.object(seeit, "find", lambda name, typing, elements=(): FIND(name, typing, elements, ask=lambda images, prompt: reply))
        patch.start()
        self.addCleanup(patch.stop)

    def test_it_is_clicked_where_the_picture_shows_it(self):
        self.answer(does="start")
        pc.aimed(pc.pc_use)("Go", target="Canvas Game Maker")
        self.assertIn(("Click", [600, 350]), self.sent)
        self.sent.clear()
        self.assertIn("All 1 steps", pc.aimed(pc.pc_steps)(["click Go"], target="Canvas Game Maker"))
        self.assertIn(("Click", [600, 350]), self.sent)

    def test_what_it_does_counts_whatever_you_called_it(self):
        for does, reason, asked in (("send", "user_no", 1), ("delete", "user_no", 1), ("pay", "money_page", 0)):
            self.answer(does=does)
            for use in (lambda: pc.aimed(pc.pc_use)("the arrow", target="Canvas Game Maker"),
                        lambda: pc.aimed(pc.pc_steps)(["click the arrow"], target="Canvas Game Maker")):
                confirm.begin_turn("press the arrow")
                self.asked.clear()
                self.assertEqual((use().reason, len(self.asked)), (reason, asked), does)
        self.assertNotIn("Click", [tool for tool, _ in self.sent])

    def test_a_password_box_in_a_picture_is_refused(self):
        self.answer(password=True)
        self.assertEqual(pc.aimed(pc.pc_use)("Code", "1234", target="Canvas Game Maker").reason, "password")

    def test_not_found_or_not_sure_clicks_nothing(self):
        for wrong in ({"found": False}, {"found": "yes"}, {"box_2d": [600, 0, 400, 10]}, {"box_2d": [0, 0, 2000, 10]}, {"box_2d": None}):
            self.answer(**wrong)
            self.assertEqual(pc.aimed(pc.pc_use)("Go", target="Canvas Game Maker").reason, "not_found")
        self.assertNotIn("Click", [tool for tool, _ in self.sent])

    def test_a_control_that_changed_since_is_not_clicked(self):
        self.answer()
        found = pc._by_eye("Go", False)
        self.assertTrue(pc._still_there(found, found[0], found[1]))
        self.colour = "black"
        self.assertFalse(pc._still_there(found, found[0], found[1]))

    def test_no_picture_leaves_the_pc_when_it_may_not(self):
        ask = mock.Mock()
        with mock.patch.object(sight, "picture_block", lambda title, elements=(): "a password field is on screen"):
            self.assertIsNone(seeit.find("Go", False, ask=ask))
        with mock.patch.object(gamemode, "why", lambda: "a game is running"):
            self.assertIsNone(seeit.find("Go", False, ask=ask))
        ask.assert_not_called()
        for title in ("Bank - [InPrivate] - Microsoft Edge", "News - Google Chrome (Incognito)"):
            self.assertTrue(sight.is_sensitive(title), title)


class Honest(Base):
    def setUp(self):
        super().setUp()
        self.window = self.app(Window("*story - Zorp", [(10, 10, "edit", "Page"), (10, 30, "button", "Home"), (10, 50, "button", "Menu")]))
        self.copies = 5
        patch = mock.patch.object(winapi, "clipboard_count", lambda: self.copies)
        patch.start()
        self.addCleanup(patch.stop)
        for thing, name, value in ((pc, "PROOF_WAIT", 0),):
            patch = mock.patch.object(thing, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def press(self, keys, then=lambda: None):
        with mock.patch.object(pc, "_do_press", lambda k: then() or res.ok("sent", "Windows took the command")):
            return pc.aimed(pc.pc_press)(keys, target="Zorp")

    def test_saved_only_when_the_mark_is_gone(self):
        self.assertEqual(self.press("ctrl+s").status, res.UNCONFIRMED)
        self.assertEqual(self.press("ctrl+s", lambda: setattr(self.window, "front", "Save As")).reason, "needs_name")
        self.window.front = "*story - Zorp"
        self.assertEqual(self.press("ctrl+s", lambda: setattr(self.window, "front", "story - Zorp")).status, res.OK)

    def test_copied_only_when_the_clipboard_changed(self):
        self.assertEqual(self.press("ctrl+c").status, res.UNCONFIRMED)
        self.assertEqual(self.press("ctrl+c", lambda: setattr(self, "copies", 6)).status, res.OK)

    def test_your_text_is_asked_about_in_any_app(self):
        with mock.patch.object(fastpc, "in_document", lambda: True), mock.patch.object(fastpc, "selected", lambda: "1200"):
            self.assertIn("Replace", fileguard.replace_question("Budget - Zorp Sheets", "write 5", fastpc.selected))
            self.assertIsNone(fileguard.replace_question("Budget - Zorp Sheets", "write 5", lambda: ""))
        self.assertIsNone(fileguard.replace_question("Search - Zorp", "write 5", lambda: "old words"))  # one line, not a document

    def test_wiping_a_box_that_holds_your_words_asks(self):
        pc.look_again()
        box = {"kind": "edit", "name": "Page", "password": False, "text": "my own words", "rect": (0, 0, 50, 20)}
        with mock.patch.object(fastpc, "field", lambda *a: box):
            self.assertEqual(pc.pc_type("new", 10, 10, clear=True).reason, "user_no")
            self.assertIn('Replace what is in "Page"', self.asked[0])
            pc._my_words.append(pc._squash("my own words"))
            self.assertIsNone(pc._type_reason("new", 10, 10, clear=True))
            pc._remember_words("a second line")
            box["text"] = "my own words\na second line"  # typed in two goes: still all his
            self.assertIsNone(pc._type_reason("new", 10, 10, clear=True))
            box["text"] += " and yours"
            self.assertEqual(pc._type_reason("new", 10, 10, clear=True), "replace")

    def test_a_password_box_refuses_every_way_of_putting_text_in(self):
        with mock.patch.object(fastpc, "field", lambda *a: {"password": True}):
            for name, args, refused in (("Type", {"text": "x"}, True), ("Shortcut", {"shortcut": "ctrl+v"}, True), ("Shortcut", {"shortcut": "A"}, True),
                                        ("Shortcut", {"shortcut": "tab"}, False)):
                self.assertEqual(getattr(pc._guard(name, args), "reason", None) == "password", refused, args)

    def test_a_refusal_stays_a_refusal(self):
        no = res.refused(pc.PASSWORD, "password", say=pc.PASSWORD_SAY)
        with mock.patch.object(pc, "_do_press", lambda k: no):  # the screen check after it must not turn it into "maybe"
            said = pc.aimed(pc.pc_press)("h", target="Zorp")
        self.assertEqual((said.status, said.reason, said.say), (res.REFUSED, "password", pc.PASSWORD_SAY))

    def test_a_website_is_open_only_when_a_browser_shows(self):
        with mock.patch.object(apps, "_can_verify", True), mock.patch.object(apps, "_start_browser", lambda url: True), mock.patch.object(apps, "BROWSER_SECONDS", 0):
            self.window.front = "Notepad"
            self.assertEqual(apps.open_website("https://example.com").status, res.UNCONFIRMED)
            self.window.front = "Example - Microsoft Edge"
            self.assertEqual(apps.open_website("https://example.com").status, res.OK)


class Settings(unittest.TestCase):
    def setUp(self):
        self.pc = mock.Mock(**{"get_volume.return_value": 40, "get_brightness.return_value": None, "get_dark.return_value": False})
        patch = mock.patch.object(control, "windows", lambda: self.pc)
        patch.start()
        self.addCleanup(patch.stop)
        self.addCleanup(control._undo.clear)
        intent.set_user_text("make it brighter")

    def test_a_page_that_was_only_opened_is_never_done(self):
        for name, value in (("brightness", "50"), ("mouse pointer", "bigger"), ("night light", "on")):
            self.assertEqual(control.setting(name, value).status, res.PARTIAL, name)

    def test_read_and_bad_values(self):
        self.assertIn("40", control.setting("Volume"))
        self.assertIn("off", control.setting("dark mode"))
        for name, value in (("volume", "loud"), ("dark mode", "maybe"), ("resolution", "big"), ("action speed", "warp"), ("dark mode", "")):
            reply = control.setting(name, value)
            self.assertTrue(reply.reason == "bad_arguments" or not value, name)
        self.pc.set_volume.assert_not_called()

    def test_working_slower_shows_and_waits(self):
        before = pc.config.PC_PACE
        self.addCleanup(setattr, pc.config, "PC_PACE", before)
        self.assertEqual(control.setting("action speed", "slow").status, res.OK)
        self.assertGreater(pc.config.PC_PACE, 1)
        control.setting("action speed", "fast")
        self.assertEqual(pc.config.PC_PACE, 0)

    def test_fans_only_switch_between_your_saved_configurations(self):
        folder = Path(tempfile.mkdtemp())
        (folder / "Configurations").mkdir()
        for name in ("Silent", "Full speed", "Full silence"):
            (folder / "Configurations" / f"{name}.json").write_text("{}")
        program, ran = folder / fans.PROGRAM, []
        start = lambda exe, arguments: ran.append(arguments) or True  # noqa: E731
        self.assertEqual(fans.use("silent", program, start).status, res.UNCONFIRMED)  # it cannot be read back, so never "done"
        self.assertEqual(ran, ['-m -c "Silent.json"'])
        for name in ("", "full", "turbo"):
            self.assertIn("Silent", fans.use(name, program, start))
        self.assertEqual(len(ran), 1)
        self.assertEqual(fans.use("silent", program, lambda *a: False).status, res.FAILED)
        with mock.patch.object(fans, "find_program", lambda: None):
            self.assertEqual(fans.use("silent").reason, "not_installed")


if __name__ == "__main__":
    unittest.main()
