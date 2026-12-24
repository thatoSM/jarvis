"""Gate: moments from logs\\jarvis.log of 24 December. Names and tab titles are changed: this repository is public.

Each class is one moment. Every pull request must pass these."""
import asyncio
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import replay
from jarvis import chesscoach, chesstalk, config, features, gamemode, gpumanager, screenread, sight, turnlog, winfocus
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


class At1307Comma(unittest.TestCase):
    def test_a_comma_after_a_filler_word_is_still_a_command(self):
        for said in ("Okay, close the tab that you just created.", "So, um, what time is it", "Hey, Jarvis, open the browser"):
            self.assertTrue(chesstalk.is_for_him(said), said)

    def test_a_follow_up_or_complaint_is_never_ignored(self):
        for said in ("You didn't close the tab. It's still open.", "Still.", "No, that's the wrong tab.", "It didn't work.",
                     "You haven’t done it"):
            self.assertTrue(chesstalk.is_for_him(said), said)

    def test_talk_to_someone_else_is_still_left_alone(self):
        for said in ("Looking at him in that video he must be saying maybe I should tell her", "new clothes. Chatting with her and, you know."):
            self.assertFalse(chesstalk.is_for_him(said), said)


class At1307Coach(unittest.TestCase):
    """The coach had been switched on by hand, and the browser showed an ordinary page."""

    def setUp(self):
        data_dir(self)
        features.set_on("chess", True)

    def front(self, title):
        patched(self, sight, "foreground_title", lambda: title)

    def test_off_in_every_other_app_even_when_switched_on_by_hand(self):
        self.front("Some song - video site - Google Chrome")
        self.assertFalse(chesscoach.listening())
        self.assertFalse(chesscoach.owns("is that a good move"))
        self.assertIsNone(chesscoach.job("what is the best move"))

    def test_on_over_a_chess_page_and_off_again_after_it(self):
        self.front("Analysis board • lichess.org - Google Chrome")
        self.assertTrue(chesscoach.listening())
        self.front("Inbox - Google Chrome")
        self.assertFalse(chesscoach.listening())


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
        self.assertTrue(gamemode.active())

    def close(self):
        self.full_screen, self.open = False, set()

    def test_it_ends_by_itself_with_no_question(self):
        self.play()
        self.close()
        self.assertFalse(gamemode.active())
        self.assertIsNone(gamemode.why())
        self.assertFalse(gamemode.tick(True))

    def test_switching_away_from_a_game_that_still_runs_keeps_it_on(self):
        self.play()
        self.full_screen = False
        self.assertIsNotNone(gamemode.why())

    def test_full_screen_browser_video_is_not_remembered(self):
        patched(self, winfocus, "front_program", lambda: (7, "chrome.exe"))
        self.full_screen = True
        self.assertTrue(gamemode.active())
        self.full_screen = False
        self.assertFalse(gamemode.active())

    def test_a_leftover_held_state_is_cleared_at_start(self):
        (config.DATA_DIR / "gamemode.json").write_text('{"held": true, "asked": true}', encoding="utf-8")
        gamemode.clear_leftover()
        self.assertFalse(gamemode.active())
        self.assertNotIn("held", (config.DATA_DIR / "gamemode.json").read_text(encoding="utf-8"))

    def test_on_by_hand_stays_until_you_turn_it_off(self):
        gamemode.set_on(True)
        gamemode.clear_leftover()
        self.assertTrue(gamemode.active())
        gamemode.set_on(False)
        self.assertFalse(gamemode.active())


class At1306Pictures(unittest.TestCase):
    def setUp(self):
        data_dir(self)
        features.set_on("rules", True)
        gamemode.set_on(True)

    def test_no_picture_leaves_by_any_path(self):
        sent, grabbed = [], []
        watcher = sight.Sight(sent.append, lambda: True, grab=lambda: grabbed.append(1) or (b"jpeg", None), title=lambda: "Game")
        self.assertEqual(watcher.tick(), "private")
        self.assertFalse(watcher.offer_screenshot(b"picture"))
        self.assertRaises(RuntimeError, sight.grab_screen)
        self.assertRaises(screenread.ScreenReadError, screenread._grab_local)
        self.assertIsNone(screenread._grab_helper())
        answer = screenread.read_screen("what is on my screen", grab=lambda: grabbed.append(2), title=lambda: "Notes")
        self.assertEqual(answer.status, res.REFUSED)
        screenread.stream_answer("what is on my screen", lambda _s: None, grab=lambda: grabbed.append(3), title=lambda: "Notes")
        self.assertIsNone(pc._grab_sig())
        self.assertEqual((sent, grabbed), ([], []))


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

    def test_no_match_names_the_closest_tab_and_does_not_search(self):
        self.open_tabs("Inbox", "Clock", "Harvest - video site")
        self.r.tool(tabs.pc_tabs)
        self.r.tool(apps.open_website)
        self.r.hears("Can you open the Zephyr tab in my browser?")
        first = self.r.calls("pc_tabs", action="switch", names=["Zephyr"])
        self.assertIn("The closest is", first)
        second = self.r.calls("open_website", url="https://www.google.com/search?q=Zephyr")
        self.assertIn("did not search", second)


class At1307Speed(unittest.TestCase):
    def test_an_ignored_turn_is_not_a_speed_figure(self):
        r = replay.Replay(self)
        r.s._turn = turnlog.new(0.0)
        r.s._turn["first"] = 0.19
        r.s._ignore(r.c, r.p)
        self.assertIsNone(r.s._turn)
        self.assertIsNone(r.c.stage)


if __name__ == "__main__":
    unittest.main()
