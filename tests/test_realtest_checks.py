"""Every check the realtest uses has a case that must pass and a case that must fail. A check that cannot fail proves nothing.
The browser ones are also tried in real Chrome and Edge: tests/windows_checks_smoke.py."""
import inspect
import unittest
from datetime import datetime
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis.realtest import cases


class World:
    """What Windows would report."""

    def __init__(self, titles=(), front="", inside="", tabs=(), big=False, small=False):
        self.big, self.small = big, small
        self.titles, self.front, self.inside, self.tabs = list(titles), front, inside, list(tabs)

    def patches(self):
        env = cases.env
        return [mock.patch.object(cases, "_wait", lambda test, seconds=8.0: test()),
                mock.patch.object(env, "titles", lambda: self.titles),
                mock.patch.object(env, "has_window", lambda part: any(part.lower() in t.lower() for t in self.titles)),
                mock.patch.object(env, "windows", lambda: [(i, t, "x") for i, t in enumerate(self.titles, 1)]),
                mock.patch.object(env, "foreground_title", lambda: self.front),
                mock.patch.object(env, "is_maximized", lambda part: self.big),
                mock.patch.object(env, "is_minimized", lambda part: self.small),
                mock.patch.object(env, "foreground_window", lambda: 1),
                mock.patch.object(env, "inside_text", lambda *a, **k: self.inside),
                mock.patch.object(env, "inside_window", lambda *a, **k: self.inside),
                mock.patch.object(cases.winfocus, "is_browser", lambda title: "Chrome" in title),
                mock.patch.object(cases.uia, "tabs", lambda hwnd: self.tabs),
                mock.patch.object(cases, "test_window", 1),
                mock.patch.object(cases, "tabs_before", {"YouTube": {}}),
                mock.patch.object(cases, "_now", lambda: datetime(2026, 12, 22, 17, 13))]


CHROME = " - Google Chrome"
# factory -> (the check, a world and answer that must pass, a world and answer that must fail)
TABLE = {
    "window": (lambda: cases.window("Notepad"), (World(["Untitled - Notepad"]), ""), (World(["Paint"]), "")),
    "any_window": (lambda: cases.any_window("League", "Riot"), (World(["Riot Client"]), ""), (World(["Steam"]), "")),
    "new_tab": (lambda: cases.new_tab("YouTube"), (World(["x" + CHROME], tabs=["Inbox", "YouTube"]), ""), (World(["x" + CHROME], tabs=["Inbox"]), "")),
    "closed": (lambda: cases.closed("Paint"), (World(["Notepad"]), ""), (World(["Untitled - Paint"]), "")),
    "maximized": (lambda: cases.maximized("Paint"), (World(big=True), ""), (World(), "")),
    "minimized": (lambda: cases.minimized("Paint"), (World(small=True), ""), (World(), "")),
    "clock_app": (lambda: cases.clock_app, (World(["Clock"]), ""), (World(["Clock" + CHROME]), "")),
    "front": (lambda: cases.front("Calculator"), (World(front="Calculator"), ""), (World(front="Notepad"), "")),
    "inside": (lambda: cases.inside("Notepad", "apples", "bananas"), (World(inside="VALUE: apples\nbananas"), ""), (World(inside="VALUE: apples"), "")),
    "once_in": (lambda: cases.once_in("Notepad", "bundles"), (World(inside="VALUE: bundles"), ""), (World(inside="VALUE: bundles bundles"), "")),
    "calc_shows": (lambda: cases.calc_shows(42), (World(inside="NAME: Display is 42"), ""), (World(inside="NAME: Display is 420\nNAME: 4"), "")),
    "search_box": (lambda: cases.search_box("notepad"), (World(front="Search", inside="VALUE: notepad"), ""),
                   (World(front="Search", inside="NAME: notepad, App"), "")),
    "right_time": (lambda: cases.right_time(), (World(), "It is 17:13."), (World(), "It is 5:40.")),
    "todays_day": (lambda: cases.todays_day, (World(), "It is Tuesday."), (World(), "It is Monday.")),
    "both": (lambda: cases.both(cases.says("paris"), cases.says("france")), (World(), "Paris, France"), (World(), "Paris")),
    "says": (lambda: cases.says(r"orbit|planet"), (World(), "It orbits a planet."), (World(), "It is cheese.")),
    "title_mark": (lambda: cases.title_mark("OPENED"), (World(["OPENED" + CHROME]), ""), (World(["Jarvis test page" + CHROME]), "")),
    "tabs_gone": (lambda: cases.tabs_gone("GitHub", kept=("Inbox",)), (World(tabs=["Inbox jarvis-test"]), ""),
                  (World(tabs=["Inbox jarvis-test", "GitHub jarvis-test"]), "")),
    "says_numbers": (lambda: cases.says_numbers((-7, -3), (-15, 0)), (World(), "Domain -7 to -3, range -15 to 0."),
                     (World(), "Domain -7 to -3, range 0 to 15.")),
}


class EveryCheckCanPassAndFail(unittest.TestCase):
    def run_check(self, make, world, answer):
        patches = world.patches()
        for p in patches:
            p.start()
        try:
            return make()(answer)[0]
        finally:
            for p in reversed(patches):
                p.stop()

    def test_each_one(self):
        for name, (make, good, bad) in TABLE.items():
            with self.subTest(name):
                self.assertTrue(self.run_check(make, *good), "did not pass when it should")
                self.assertFalse(self.run_check(make, *bad), "passed when it must fail")

    def test_no_check_is_left_out(self):
        makes_a_check = {name for name, f in inspect.getmembers(cases, inspect.isfunction)
                         if not name.startswith("_") and f.__module__ == cases.__name__ and "def check(" in inspect.getsource(f)}
        makes_a_check |= {"clock_app", "todays_day"}
        self.assertEqual(sorted(makes_a_check - set(TABLE)), [])

    def test_the_inline_checks_of_the_cases(self):
        by_id = {c.id: c for c in cases.CASES}
        self.assertTrue(self.run_check(lambda: by_id["run_box"].check, World(["Command Prompt"]), ""))
        self.assertFalse(self.run_check(lambda: by_id["run_box"].check, World(["Run"]), ""))
        for answer, ok in (("There is no League of Legends here.", True), ("Opening it now.", False)):
            with mock.patch.object(cases.env, "which", lambda name: False):
                self.assertEqual(self.run_check(lambda: by_id["log_league"].check, World(), answer), ok, answer)
        self.assertTrue(self.run_check(lambda: by_id["no_such_app"].check, World(), "There is no app called that."))
        self.assertFalse(self.run_check(lambda: by_id["no_such_app"].check, World(), "Opened it for you."))


class TypedTwice(unittest.TestCase):
    def test_a_second_copy_on_the_next_line_is_seen(self):
        with mock.patch.object(cases.env, "inside_text", lambda title: "WINDOW: Notepad\nVALUE: bundles\nbundles"), \
                mock.patch.object(cases, "_wait", lambda test: test()):
            self.assertFalse(cases.once_in("Notepad", "bundles")("")[0])


if __name__ == "__main__":
    unittest.main()
