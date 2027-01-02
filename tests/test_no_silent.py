"""2 January: "Open Notepad" ended with no answer; "open X" took 9 s; and on 31 December "Jarvis" was heard as "Avis", which opened avis.com."""
import unittest
from unittest import mock

import conversation as conv  # noqa: F401  (fake SDK and sound library first)
from jarvis import config, live, request, result as res
from tests import replay


def opened(words, *results):
    req = request.Request(words)
    for name, result in results:
        req.results.append((name, result))
    return req


OK = res.ok("Notepad is open.", "its window is there")


class OneStep(unittest.TestCase):
    def test_open_x_proven_is_said_at_once(self):
        for words in ("Open Notepad.", "Jarvis, please open Edge.", "Can you open the calculator for me?"):
            self.assertEqual(live._one_proven_step(opened(words, ("open_app", OK))), "Notepad is open.", words)

    def test_anything_more_goes_the_usual_way(self):
        for words in ("Open Notepad and type hello.", "Open Notepad, then close it.", "Open a new tab.", "What is open?"):
            self.assertEqual(live._one_proven_step(opened(words, ("open_app", OK))), "", words)
        self.assertEqual(live._one_proven_step(opened("Open Notepad.", ("open_app", OK), ("pc_type", OK))), "")
        self.assertEqual(live._one_proven_step(opened("Open Notepad.", ("open_app", res.unconfirmed("I asked for it.", "no window")))), "")


class SaidAtOnce(unittest.TestCase):
    def test_with_the_solver_on_the_proven_line_waits_for_nobody(self):
        r = replay.Replay(self)
        r.fake("open_app", res.ok("Notepad is open.", "its window is there"))
        r.recv(said="Open Notepad.")
        with mock.patch.object(config, "SOLVER", True):
            r.calls("open_app", app_name="notepad")
        self.assertEqual((r.c.truth, r.c.request.judged), ("Notepad is open.", True))


class TheNameIsNeverACommand(unittest.TestCase):
    def test_a_lone_word_like_the_name(self):
        for word in ("Avis.", "Jarvis", "Arvis?", "Jervis."):
            self.assertTrue(live._only_my_name(word), word)
        for words in ("Open Avis.", "Notepad.", "Stop.", "Mavis Beacon"):
            self.assertFalse(live._only_my_name(words), words)

    def test_nothing_opens(self):
        r = replay.Replay(self)
        r.fake("open_website", "Opened avis.com.")
        r.recv(said="Avis.")
        self.assertIn("only your name", r.calls("open_website", url="avis.com"))
        self.assertEqual(r.ran, [])


class HeardYou(unittest.TestCase):
    def test_one_tick_within_a_second(self):
        r = replay.Replay(self)
        r.recv(said="Open Notepad.")
        ticks = []
        with mock.patch.object(r.s, "soft_cue", lambda: ticks.append(1)), mock.patch.object(live.quiet, "muted", lambda: False):
            start = r.c.last_user_text_at
            for now in (start + 0.3, start + 0.9, start + 1.5, start + 2.5):
                r.s._heard_you(r.c, r.p, now)
        self.assertEqual(len(ticks), 1)


if __name__ == "__main__":
    unittest.main()
