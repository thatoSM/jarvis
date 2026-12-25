"""The real watcher behind "close the Riot Client when League of Legends appears" (25 Dec 11:42:53)."""
import types
import unittest
from unittest import mock

from jarvis import claims, windowcmd, winfocus
from jarvis import result as res
from jarvis.tools import timers, watcher

RIOT, LEAGUE = (1, "Riot Client"), (2, "League of Legends")


class Watch(unittest.TestCase):
    def setUp(self):
        self.open, self.shut, self.said = [RIOT], [], []
        for patch in (mock.patch.object(winfocus, "windows", lambda: list(self.open)),
                      mock.patch.object(windowcmd, "shut", lambda h: self.shut.append(h) or True),
                      mock.patch.object(windowcmd, "_blocked", lambda: None),
                      mock.patch.object(watcher.threading, "Thread", lambda **kw: types.SimpleNamespace(start=lambda: None)),
                      mock.patch.object(timers, "_notify", self.said.append)):
            patch.start()
            self.addCleanup(patch.stop)
        watcher._watches.clear()

    def only(self):
        return next(iter(watcher._watches.values()))

    def test_it_waits_then_closes_the_window_and_reports(self):
        reply = watcher.close_when_appears("League of Legends", "Riot Client")
        self.assertEqual(reply.status, res.OK)
        watch = self.only()
        self.assertEqual(watcher._step(watch, 0), "")
        self.assertEqual(self.shut, [])
        self.open.append(LEAGUE)
        self.assertEqual(watcher._step(watch, 0), "league of legends is open, so I closed riot client.")
        self.assertEqual(self.shut, [1])  # the window only: nothing here can end a process or a service

    def test_a_browser_tab_about_it_is_not_the_app(self):
        watcher.tell_when_appears("League of Legends")
        self.open.append((3, "League of Legends - Google Chrome"))
        self.assertEqual(watcher._step(self.only(), 0), "")

    def test_unsaved_work_is_never_closed(self):
        self.open = [(4, "*notes.txt - Notepad")]
        watcher.close_when_appears("Calculator", "Notepad")
        self.open.append((5, "Calculator"))
        self.assertIn("unsaved work", watcher._step(self.only(), 0))
        self.assertEqual(self.shut, [])

    def test_already_open_starts_nothing(self):
        self.open.append(LEAGUE)
        reply = watcher.close_when_appears("League of Legends", "Riot Client")
        self.assertEqual(reply.status, res.FAILED)
        self.assertEqual(watcher._watches, {})

    def test_it_gives_up_out_loud_and_can_be_stopped(self):
        watcher.tell_when_appears("Calculator")
        self.assertIn("did not appear", watcher._step(self.only(), self.only()["ends"]))
        self.assertEqual(watcher.stop_watching_windows().status, res.OK)
        self.assertEqual(watcher._watches, {})

    def test_the_promise_is_allowed_only_for_what_was_started(self):
        def ran(name):
            return types.SimpleNamespace(results=[(name, types.SimpleNamespace(status="ok"))], words="")
        close = "I'll close the Riot Client when League opens."
        self.assertEqual(claims.unproven(ran("close_when_appears"), close), "")
        self.assertEqual(claims.unproven(ran("tell_when_appears"), close), "later")
        self.assertEqual(claims.unproven(ran("tell_when_appears"), "I'll let you know when League opens."), "")
        self.assertEqual(claims.unproven(ran("close_when_appears"), "I'll click Play when League opens."), "later")


if __name__ == "__main__":
    unittest.main()
