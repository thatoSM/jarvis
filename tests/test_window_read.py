"""Checks read the target window inside Jarvis, and steps click and type by name."""
import unittest
from unittest import mock

import conversation  # noqa: F401  (fake SDK and sound library first)
from jarvis import confirm, fastpc, intent, sight, winfocus
from jarvis import result as res
from jarvis.tools import pc


class Window:
    """One app as Windows would list it: names by window title, the front one last."""

    def __init__(self, title, elements):
        self.windows = {title: elements}
        self.front = title
        self.clicked = []
        self.on_click = {}

    def read(self, match=None):
        lines = []
        for title, elements in self.windows.items():
            lines.append(f'window "{title}"')
            lines += [fastpc.element_line(*e) for e in elements]
        return "\n".join(lines)

    def call(self, name, args, timeout=None):
        if name == "Snapshot":
            raise AssertionError("the whole screen was read")
        if name == "Click":
            x, y = args["loc"]
            done = next(e[3] for es in self.windows.values() for e in es if (e[0], e[1]) == (x, y))
            self.clicked.append(done)
            self.on_click.get(done, lambda: None)()
        return res.ok("done", "sent")


class Base(unittest.TestCase):
    def setUp(self):
        for thing, name, value in ((pc.stopflag, "refusal", lambda: None), (pc, "NAME_WAIT", 0), (pc.config, "PC_PICTURE_VERIFY", False),
                                   (pc.config, "PC_STEP_LOG", pc.config.DATA_DIR / "test-steps.csv"),
                                   (winfocus, "focus", lambda match, wait=0.3: True), (pc.health, "screen_locked", lambda: False),
                                   (pc.health, "window_is_elevated", lambda: False), (pc.fileguard, "visible_secret", lambda: None)):
            patch = mock.patch.object(thing, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.asked = []
        confirm.set_confirmer(lambda question: self.asked.append(question) or False)
        confirm.begin_turn("open the channel")
        intent.set_user_text("open the channel")
        pc.forget_screen()
        self.addCleanup(pc.forget_screen)

    def app(self, app):
        for thing, name, value in ((fastpc, "read_window", app.read), (pc, "_call", app.call), (sight, "foreground_title", lambda: app.front)):
            patch = mock.patch.object(thing, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        return app


class ByName(Base):
    def test_one_look_at_a_page_does_not_slow_every_later_check(self):
        pc._last_dom = True
        pc.forget_screen()
        self.assertFalse(pc._last_dom)

    def test_a_click_in_the_middle_looks_for_the_next_name_again(self):
        app = self.app(Window("YouTube", [(10, 10, "hyperlink", "Beta Squad"), (10, 30, "button", "Home"), (10, 50, "button", "Menu")]))
        app.on_click["Beta Squad"] = lambda: app.windows.update(YouTube=[(20, 20, "tab item", "Videos"), (1, 1, "button", "Home"), (2, 2, "button", "Menu")])
        reply = pc.aimed(pc.pc_steps)(["click Beta Squad", "click Videos"], target="YouTube")
        self.assertEqual(app.clicked, ["Beta Squad", "Videos"])
        self.assertIn("All 2 steps done", reply)

    def test_a_name_that_is_not_there_stops_and_says_so(self):
        app = self.app(Window("YouTube", [(10, 10, "hyperlink", "Beta Squad"), (10, 30, "button", "Home"), (10, 50, "button", "Menu")]))
        reply = pc.aimed(pc.pc_steps)(["click Beta Squad", "click Playlists"], target="YouTube")
        self.assertEqual(app.clicked, ["Beta Squad"])
        self.assertIn("no control called 'Playlists'", reply)

    def test_a_near_miss_is_not_clicked(self):
        app = self.app(Window("YouTube", [(10, 10, "hyperlink", "Beta Squid"), (10, 30, "button", "Home"), (10, 50, "button", "Menu")]))
        self.assertIn("no control called", pc.aimed(pc.pc_steps)(["click Beta Squad"], target="YouTube"))
        self.assertEqual(app.clicked, [])


class Dialogs(Base):
    """"Save changes?" is a window of its own, and it belongs to the app."""

    def test_the_apps_dialog_is_seen_and_dont_save_still_asks(self):
        app = self.app(Window("story - Notepad", [(10, 10, "menu item", "File"), (10, 30, "button", "Close Tab"), (10, 50, "menu item", "Edit")]))

        def ask_to_save():
            app.windows["Notepad"] = [(100, 100, "text", "Do you want to save changes?"), (100, 120, "button", "Save"), (140, 120, "button", "Don't save")]
            app.front = "Notepad"
        app.on_click["File"] = ask_to_save
        with mock.patch.object(fastpc, "owner_title", lambda hwnd: "story - Notepad" if app.front == "Notepad" else ""):
            reply = pc.aimed(pc.pc_steps)(["click File"], target="story - Notepad")
            self.assertIn("Do you want to save changes?", reply)
            stopped = pc.aimed(pc.pc_steps)(["click Don't save"], target="story - Notepad")
        self.assertEqual((stopped.reason, len(self.asked)), ("user_no", 1))
        self.assertEqual(app.clicked, ["File"])

    def test_only_the_apps_own_dialog_counts_as_the_app(self):
        with mock.patch.object(sight, "foreground_title", lambda: "Save As"), mock.patch.object(winfocus, "focus", lambda match, wait=0.3: False):
            for owner, refused in (("story - Notepad", False), ("Other - Paint", True)):
                with mock.patch.object(fastpc, "owner_title", lambda hwnd: owner):
                    pc._aim.name = "Notepad"
                    self.addCleanup(setattr, pc._aim, "name", "")
                    self.assertEqual(pc._right_window("Shortcut", {"shortcut": "tab"}) is not None, refused, owner)


class Fallback(Base):
    def test_the_whole_screen_is_read_when_the_window_cannot_say(self):
        calls = []
        with mock.patch.object(fastpc, "read_window", lambda match=None: None), \
                mock.patch.object(pc, "_call", lambda name, args, timeout=None: calls.append(name) or res.ok('(1,1) button "A"  [action: click]', "sent")):
            self.assertIsNone(pc.look_again())
        self.assertEqual((calls, pc._source), (["Snapshot"], "screen"))

    def test_a_password_box_is_marked_the_same_way(self):
        pc.remember_screen(fastpc.element_line(5, 5, "edit", "Secret", password=True))
        self.assertTrue(pc._is_secret_field(pc.element_at(5, 5)))


if __name__ == "__main__":
    unittest.main()
