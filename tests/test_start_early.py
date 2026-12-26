"""Point 3: while you are still talking he opens the app you named; everything that cannot be undone waits for the whole sentence."""
import threading
import time
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)
from jarvis import live, names
from jarvis import result as res
from jarvis.tools import apps

INSTALLED = ["Spotify", "Word", "Notepad", "Visual Studio Code", "Steam"]


class WhatIsCertain(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(names, "installed", lambda: INSTALLED)
        patch.start()
        self.addCleanup(patch.stop)

    def test_the_app_is_opened_once_something_follows_it(self):
        for said, app in (("Open Spotify and play", "Spotify"), ("hey Jarvis, can you open up Notepad and then write", "Notepad"),
                          ("please launch visual studio code, then", "visual studio code"), ("Open the Spotify app because I", "Spotify")):
            self.assertEqual(apps.named_first(said).lower(), app.lower(), said)

    def test_a_guess_is_never_opened(self):
        for said in ("Open Spotify", "open word", "Open Word documents and", "open the door and", "don't open Spotify and", "I opened Spotify and",
                     "delete Notepad and", "send it and", "open Spotifi and", "open steam and play", "should I open Spotify and", "", None):
            self.assertEqual(apps.named_first(said), "", said)


class NeverTwice(unittest.TestCase):
    def test_the_models_own_call_waits_for_the_early_one(self):
        running, most = [], []

        def slow(app_name, key):
            running.append(key)
            most.append(len(running))
            time.sleep(0.1)
            running.remove(key)
            return res.ok("Opened.", "a window")
        with mock.patch.object(apps, "_open_app", slow):
            both = [threading.Thread(target=apps.open_app, args=(name,)) for name in ("Spotify", "spotify")]
            for t in both:
                t.start()
            for t in both:
                t.join()
        self.assertEqual(most, [1, 1])
        self.assertEqual(apps._opening, {})


class InTheConversation(unittest.TestCase):
    def setUp(self):
        self.now, self.opened = 100.0, []
        self.s = live.LiveSession(connect=None, models=["m"], clock=lambda: self.now)
        self.c = live._Convo(lambda: self.now)
        self.c.locked = True
        self.words = "open spotify and play"
        self.s.ahead = (lambda audio: self.words, lambda said: "spotify" if " and " in said else "")
        self.s._run_tool = lambda name, args, req: self.opened.append((name, args))

    def talk(self, seconds):
        for _ in range(int(seconds * 20)):
            self.now += 0.05
            self.c.spoke_at = self.now
            self.s._start_early(self.c, self.now, lambda line: None)
            for t in threading.enumerate():
                if t.name == "start-early":
                    t.join()

    def test_once_and_only_while_you_talk(self):
        self.talk(0.8)
        self.assertEqual(self.opened, [])
        self.talk(4)
        self.assertEqual(self.opened, [("open_app", {"app_name": "spotify"})])

    def test_not_without_your_voiceprint(self):
        self.c.locked = False
        self.talk(4)
        self.assertEqual(self.opened, [])

    def test_a_question_that_waits_for_yes_stops_it(self):
        with mock.patch.object(live.confirm, "is_asking", lambda: True):
            self.talk(4)
        self.assertEqual(self.opened, [])


if __name__ == "__main__":
    unittest.main()
