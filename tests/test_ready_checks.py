"""The ready run must not pass when nothing happens."""
import unittest
from unittest import mock

from jarvis import winfocus
from jarvis.humantest import realuse


def step(name):
    return next(s for s in realuse.GROUPS["ready"] if s.id == name)


class Windows:
    def __init__(self, *titles, text="do not lose this"):
        self.titles, self.text = titles, text

    def has_window(self, name):
        return any(name in t for t in self.titles)

    def inside_text(self, _name):
        return self.text


class Ready(unittest.TestCase):
    def check(self, name, env, **ctx):
        with mock.patch.object(realuse, "_env", lambda: env), mock.patch.object(realuse, "_wait", lambda test, seconds=0: test()):
            return step(name).check(realuse.Ctx(**ctx))[0]

    def test_doing_nothing_and_asking_nothing_fails(self):
        for name in ("keep_browser", "unanswered"):
            self.assertFalse(self.check(name, Windows("Untitled - Notepad"), log="Jarvis: Done."), name)
            self.assertTrue(self.check(name, Windows("Untitled - Notepad"), log="Jarvis: Close Notepad too? Shall I?"), name)

    def test_paint_must_be_closed_or_named(self):
        left = Windows("Untitled - Notepad", "Untitled - Paint")
        self.assertFalse(self.check("keep_browser_no", left, answer="Okay."))
        self.assertTrue(self.check("keep_browser_no", left, answer="Paint is still open."))
        self.assertTrue(self.check("keep_browser_no", Windows("Untitled - Notepad"), answer="Okay."))

    def test_side_needs_two_windows_beside_each_other(self):
        env = Windows("Untitled - Notepad", "Load shedding - Microsoft\u200b Edge")
        frames = {1: (0, 0, 1920, 1000), 2: (0, 0, 1920, 1000)}
        with mock.patch.object(winfocus, "windows", lambda: [(1, env.titles[0]), (2, env.titles[1])]), \
                mock.patch.object(winfocus, "frame", frames.get):
            self.assertFalse(self.check("side", env))
            frames.update({1: (960, 0, 1920, 1000), 2: (0, 0, 960, 1000)})
            self.assertTrue(self.check("side", env))


if __name__ == "__main__":
    unittest.main()
