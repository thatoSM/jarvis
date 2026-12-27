"""Gate: moments from logs\\jarvis.log of 24 December. Names and tab titles are changed: this repository is public.

Each class is one moment. Every pull request must pass these."""

import tempfile
import unittest
from pathlib import Path
from unittest import mock

import replay
from jarvis import config, features, games, gpumanager, sight, turnlog, winfocus
from jarvis import confirm
from jarvis import result as res
from jarvis.tools import apps, pc  # noqa: F401  (pc first: it imports tabs)
from jarvis.tools import tabs


def patched(test, target, name, value):
    patch = mock.patch.object(target, name, value)
    patch.start()
    test.addCleanup(patch.stop)


def data_dir(test):
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    patched(test, config, "DATA_DIR", Path(folder.name))


class At1110GameClosed(unittest.TestCase):
    def setUp(self):
        data_dir(self)
        features.set_on("rules", True)
        self.full_screen, self.open = False, set()
        patched(self, gpumanager, "game_running", lambda: self.full_screen)
        patched(self, winfocus, "front_program", lambda: (41, "game.exe") if self.full_screen else (7, "chrome.exe"))
        patched(self, winfocus, "has_window", lambda pid, name: (pid, name) in self.open)

    def play(self):
        self.full_screen, self.open = True, {(41, "game.exe")}
        self.assertTrue(games.running())

    def close(self):
        self.full_screen, self.open = False, set()

    def test_it_ends_by_itself_with_no_question(self):
        self.play()
        self.close()
        self.assertFalse(games.running())
        self.assertIsNone(games.input_refusal())
        self.assertFalse(games.tick(True))

    def test_switching_away_keeps_whisper_off_the_card_but_input_works_again(self):
        self.play()
        self.assertIsNotNone(games.input_refusal())
        self.full_screen = False
        self.assertTrue(games.running())
        self.assertIsNone(games.input_refusal())

    def test_full_screen_browser_video_is_not_remembered(self):
        patched(self, winfocus, "front_program", lambda: (7, "chrome.exe"))
        self.full_screen = True
        self.assertTrue(games.running())
        self.full_screen = False
        self.assertFalse(games.running())


class At1306Pictures(unittest.TestCase):
    """There is no game mode: a full-screen game never blocks looking at the screen."""

    def test_sight_still_works_during_a_game(self):
        data_dir(self)
        patched(self, gpumanager, "game_running", lambda: True)
        sent = []
        watcher = sight.Sight(sent.append, lambda: True, grab=lambda: (b"jpeg", None), title=lambda: "Game")
        self.assertEqual(watcher.tick(), "sent")


class At1306Tabs(unittest.TestCase):
    def setUp(self):
        self.r = replay.Replay(self)
        self.switched = []
        patched(self, tabs, "switch_to", lambda name: self.switched.append(name) or True)
        patched(self, apps.webbrowser, "open", lambda url: self.fail(f"searched: {url}"))

    def open_tabs(self, *names):
        patched(self, tabs, "read_tabs", lambda: list(names))

    def test_tabs_are_matched_by_sound(self):
        self.open_tabs("Inbox", "Hafiz song - Google Search", "Clock")
        self.assertEqual(tabs.pc_tabs("switch", ["half a song"]).status, res.OK)
        self.assertEqual(self.switched, ["Hafiz song - Google Search"])

    def test_no_match_names_the_closest_tab(self):
        self.open_tabs("Inbox", "Clock", "Harvest - video site")
        self.r.tool(tabs.pc_tabs)
        self.r.hears("Can you open the Zephyr tab in my browser?")
        first = self.r.calls("pc_tabs", action="switch", names=["Zephyr"])
        self.assertIn("The closest is", first)



if __name__ == "__main__":
    unittest.main()
