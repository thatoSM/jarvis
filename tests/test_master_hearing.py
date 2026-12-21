"""Hearing block of the master plan: a misheard word must never cause a wrong action."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (fake Gemini before jarvis.tools is imported)
from jarvis import config, confirm, correction, localcmd, michealth, names
from jarvis.tools import apps, timers

APPS = ["Google Chrome", "Chrome", "Chromecast", "Spotify", "Visual Studio Code", "Notepad", "Calculator"]


class Base(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.addCleanup(self.dir.cleanup)
        for p in (mock.patch.object(config, "DATA_DIR", Path(self.dir.name)), mock.patch.object(names, "installed", lambda: APPS * 4),
                  mock.patch.object(apps.subprocess, "Popen")):
            self.popen = p.start()
            self.addCleanup(p.stop)
        names.forget_question()

    def opened(self):
        return [c.args[0][-1] for c in self.popen.call_args_list]


class Matching(Base):
    def test_an_exact_name_acts_without_a_question(self):
        self.assertEqual(names.resolve("chrome", APPS), ("act", "Chrome"))
        self.assertEqual(names.resolve("spotifi", APPS), ("act", "Spotify"))
        self.assertEqual(names.resolve("visual studio", APPS), ("act", "Visual Studio Code"))

    def test_two_close_names_ask_one_short_question_and_the_answer_acts(self):
        self.assertEqual(localcmd.try_local("open chromec"), "Chrome or Chromecast?")
        self.assertEqual(self.opened(), [])
        localcmd.try_local("Chromecast")
        self.assertEqual(self.opened(), ["Chromecast"])

    def test_no_to_the_question_opens_nothing(self):
        localcmd.try_local("open chromec")
        self.assertEqual(localcmd.try_local("neither"), "Okay, I will leave it.")
        self.assertEqual(self.opened(), [])

    def test_a_name_that_is_not_on_the_pc_is_not_guessed(self):
        reply = apps.open_app("Zorblat")
        self.assertIn("no app called", reply)
        self.assertEqual(self.opened(), [])

    def test_the_model_path_is_told_to_ask(self):
        self.assertIn("Chrome or Chromecast?", apps.open_app("chromec"))

    def test_unsure_hearing_asks_before_a_simple_command(self):
        localcmd.mark_unsure()
        self.assertEqual(localcmd.try_local("open notepad"), "Did you mean open notepad?")
        self.assertEqual(self.opened(), [])
        localcmd.try_local("yes")
        self.assertEqual(self.opened(), ["notepad"])


class Correction(Base):
    def test_parse(self):
        self.assertEqual(correction.parse("No, I said open Spotify."), "open Spotify")
        self.assertIsNone(correction.parse("no thanks"))
        self.assertIsNone(correction.parse("I said hello to him"))

    def test_no_i_said_undoes_the_timer_and_does_the_new_one(self):
        before = set(timers._timers)
        localcmd.try_local("set a timer for 50 minutes")
        reply = localcmd.try_local("no, I said set a timer for 15 minutes")
        self.assertIn("Undone", reply)
        new = set(timers._timers) - before
        self.assertEqual(len(new), 1)
        for n in new:
            timers.cancel_number(n)

    def test_the_correction_is_saved_only_after_a_yes(self):
        for answer, saved in ((False, {}), (True, {"chromcast": "spotify"})):
            names.forget_question()
            correction.did("open chromcast")
            with mock.patch.object(confirm, "ask", lambda q: answer):
                localcmd.try_local("no, I said open spotify")
            self.assertEqual(names.corrections(), saved)


class SecondHearing(unittest.TestCase):
    def tearDown(self):
        confirm.set_second_opinion(None)
        confirm.set_confirmer(None)

    def ask(self, gemini, whisper):
        asked = []
        confirm.set_confirmer(lambda q: asked.append(q) or False)
        confirm.set_second_opinion(lambda: whisper)
        confirm.begin_turn(gemini)
        confirm.ask("Delete note #3?")
        confirm.end_turn()
        return asked[0]

    def test_a_different_number_is_read_out(self):
        self.assertIn("two different things", self.ask("delete note 3", "Delete note eight."))

    def test_the_same_words_need_no_extra_line(self):
        self.assertNotIn("two different", self.ask("delete note 3", "Jarvis, delete note three."))


class Mic(unittest.TestCase):
    def health(self):
        said = []
        with contextlib.redirect_stdout(io.StringIO()):
            yield michealth.MicHealth(said.append, window_seconds=0.1), said

    def test_muted_clipping_and_quiet_are_each_said_once(self):
        with contextlib.redirect_stdout(io.StringIO()):
            said = []
            h = michealth.MicHealth(said.append, window_seconds=0.1)
            for _ in range(12):
                h.feed(np.zeros(512, dtype=np.float32))
            self.assertEqual(len(said), 1)
            self.assertIn("silence", said[0])
            for _ in range(12):
                h.feed(np.ones(512, dtype=np.float32))
            h.request(0.002, 16.0)
            h.request(0.002, 16.0)
            h.request(0.002, 16.0)
        self.assertEqual(len(said), 3)

    def test_a_normal_mic_says_nothing(self):
        said = []
        h = michealth.MicHealth(said.append, window_seconds=0.1)
        for _ in range(12):
            h.feed(np.full(512, 0.02, dtype=np.float32))
        h.request(0.008, 8.0)
        self.assertEqual(said, [])


if __name__ == "__main__":
    unittest.main()
