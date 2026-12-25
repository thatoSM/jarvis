"""Jarvis must not hear himself in Live: the mic is shut for ALL his audio (also the local voice), and transcripts that
match what he just said are dropped. Also: one voice (soft tick), close-tab by title, timers that open a website."""
import os
import tempfile
import unittest
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "own.db")

import test_live  # noqa: F401,E402  (sets up the fake SDK types)
from jarvis import config, live  # noqa: E402
from jarvis.tools import apps, pc, timers  # noqa: E402


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


def session():
    s = live.LiveSession(connect=None, source_factory=None, player_factory=None, models=["m"], probe=lambda: True, clock=Clock())
    return s


class EchoTests(unittest.TestCase):
    def test_local_speech_is_remembered_and_its_echo_dropped(self):
        s = session()
        s.local_speak = lambda text: None
        s.say_local("Still working on it.")
        self.assertTrue(s.is_echo("Still working on it.", ""))
        self.assertTrue(s.is_echo("still working", ""))

    def test_live_answer_coming_back_is_dropped(self):
        s = session()
        self.assertTrue(s.is_echo("the answer is forty two", "Sure, the answer is forty two."))

    def test_your_own_words_are_kept(self):
        s = session()
        s.say_local("Still working on it.")
        self.assertFalse(s.is_echo("open youtube please", "Sure, the answer is forty two."))

    def test_lone_yes_long_after_he_spoke_is_you(self):
        s = session()
        s.say_local("Say yes or no.")
        s.clock.t += 30
        self.assertFalse(s.is_echo("yes", "say yes or no"))

    def test_old_local_words_are_forgotten(self):
        s = session()
        s.say_local("Still working on it.")
        s.clock.t += config.ECHO_MEMORY_SECONDS + 5
        self.assertFalse(s.is_echo("Still working on it.", ""))

    def test_mic_is_shut_while_local_voice_speaks(self):
        s = session()
        seen = []
        s.local_speak = lambda text: seen.append(s._local_busy)
        s.say_local("Hello there")
        self.assertEqual(seen, [1])  # busy during speech, which is what muted() checks
        self.assertEqual(s._local_busy, 0)
        self.assertEqual(s._last_audio_end, s.clock())  # the tail starts when he stops

    def test_soft_cue_plays_a_tick_not_a_sentence(self):
        s = session()
        played = []
        s._player = mock.Mock(write=played.append)
        spoken = []
        s.local_speak = spoken.append
        with mock.patch("threading.Timer") as timer:
            s.soft_cue()
        self.assertEqual(spoken, [])
        self.assertTrue(played and len(played[0]) > 1000)
        self.assertEqual(s._local_busy, 1)
        timer.return_value.start.assert_called()


class CloseTabTests(unittest.TestCase):
    def test_wrong_tab_is_refused_without_pressing(self):
        with mock.patch.object(pc.sight, "foreground_title", return_value="Inbox - Gmail - Google Chrome"), \
                mock.patch.object(pc, "_call") as call:
            with mock.patch("jarvis.tools.tabs.read_tabs", return_value=[]):
                self.assertIn("did not close", pc.pc_close_tab("YouTube"))
            self.assertIsNone(pc._tab_refusal("gmail"))
            call.assert_not_called()

    def test_draft_asks_plain_tab_does_not(self):
        with mock.patch.object(pc.sight, "foreground_title", return_value="Compose - Gmail"):
            self.assertTrue(pc._tab_needs_question("Gmail"))
        with mock.patch.object(pc.sight, "foreground_title", return_value="Inbox (3) - Gmail - Google Chrome"):
            self.assertFalse(pc._tab_needs_question("Gmail"))

    def test_closes_with_ctrl_w_and_no_screen_read(self):
        front = ["Inbox - Gmail - Google Chrome"]
        with mock.patch.object(pc.sight, "foreground_title", lambda: front[0]), \
                mock.patch.object(pc, "_call", side_effect=lambda *a: front.__setitem__(0, "New tab - Google Chrome") or "ok") as call:
            out = pc.pc_close_tab("Gmail")
        call.assert_called_once_with("Shortcut", {"shortcut": "ctrl+w"})
        self.assertIn("Closed", out)

    def test_is_a_tool(self):
        self.assertIn("pc_close_tab", [f.__name__ for f in pc.PC_TOOLS])


class TimerActionTests(unittest.TestCase):
    def tearDown(self):
        for e in list(timers._timers.values()):
            e["timer"].cancel()
        timers._timers.clear()

    def test_timer_opens_the_site_when_it_ends(self):
        said = []
        timers.set_notifier(said.append)
        with mock.patch.object(apps.webbrowser, "open", return_value=True) as opened:
            out = timers.set_timer(seconds=30, then_open_website="https://www.youtube.com")
            self.assertIn("youtube", out)
            number = max(timers._timers)
            timers._timers[number]["timer"].cancel()
            timers._fire(number)
        opened.assert_called_once_with("https://www.youtube.com")
        self.assertIn("done", said[0])
        timers.set_notifier(print)

    def test_bad_address_means_no_timer(self):
        self.assertIn("not set", timers.set_timer(seconds=30, then_open_website="rm -rf /"))
        self.assertFalse(timers._timers)


if __name__ == "__main__":
    unittest.main()
