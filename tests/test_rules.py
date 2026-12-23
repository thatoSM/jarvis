"""Fast rules: triggers fire on the change, input goes only to the named app in front, the never-list is fixed."""
import time
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import checkpoint, config, features, gamemode, localcmd, rules
from jarvis.tools import pc

NOTEPAD = lambda: ("Untitled - Notepad", "notepad")
TYPE = [{"do": "type", "value": "hello"}]


class Rules(unittest.TestCase):
    def setUp(self):
        rules._file().unlink(missing_ok=True)
        features.set_on("rules", True)
        gamemode.set_on(False)
        for undo in (lambda: features.set_on("rules", False), lambda: gamemode.set_on(False), lambda: rules._file().unlink(missing_ok=True)):
            self.addCleanup(undo)

    def rule(self, app="notepad", actions=TYPE, **more):
        self.assertEqual(rules.add({"on": "hotkey", "keys": "<ctrl>+j"}, actions, app, **more), "")
        return rules.load()[-1]

    def fire(self, rule, where=NOTEPAD, **check):
        sent, told = [], []
        rules.fire(rule, time.perf_counter(), told.append, sent.append, where, **{"game": False, "cheat": False, **check})
        return sent, told

    def test_input_only_to_the_named_app_in_front(self):
        rule = self.rule()
        self.assertEqual(self.fire(rule)[0], TYPE)
        sent, told = self.fire(rule, where=lambda: ("Google Chrome", "chrome"))
        self.assertEqual(sent, [])
        self.assertIn("not the window in front", told[0])

    def test_games_torn_anticheat_and_private_windows_get_alerts_only(self):
        rule = self.rule(app="chrome")
        for where, check in ((lambda: ("City | TORN - Google Chrome", "chrome"), {}), (lambda: ("WhatsApp - Google Chrome", "chrome"), {}),
                             (lambda: ("Page - Google Chrome", "chrome"), {"game": True}), (lambda: ("Page - Google Chrome", "chrome"), {"cheat": True})):
            self.assertEqual(self.fire(rule, where, **check)[0], [], where())

    def test_never_saved(self):
        for app, action in (("", TYPE[0]), ("outlook", TYPE[0]), ("torn", TYPE[0]), ("notepad", {"do": "press", "value": "ctrl+enter"}),
                            ("notepad", {"do": "press", "value": "shift+delete"}), ("notepad", {"do": "type", "value": "a\n"}),
                            ("notepad", {"do": "delete", "value": "x"})):
            self.assertNotEqual(rules.add({"on": "timer", "seconds": 5}, [action], app), "", (app, action))
        self.assertEqual(rules.load(), [])

    def test_repeat_limit_expiry_and_stop_all(self):
        rule = self.rule(repeat=2)
        self.fire(rule)
        self.fire(rule)
        self.assertEqual(rules.load(), [])
        self.rule(hours=1)
        self.assertEqual(rules.live_rules(time.time() + 7200), [])
        self.assertIn("(1)", str(localcmd.try_local("stop all rules")))

    def test_triggers_fire_on_the_change(self):
        memory, colours = {}, iter([(0, 0, 0), (0, 0, 0), (255, 0, 0), (255, 0, 0)])
        got = [rules.seen({"on": "colour", "at": [1, 1]}, memory, i, colour=lambda x, y: next(colours)) for i in range(4)]
        self.assertEqual(got, [False, False, True, False])
        memory = {}
        self.assertEqual([rules.seen({"on": "timer", "seconds": 10}, memory, t) for t in (0, 5, 10, 11, 20)], [False, False, True, False, True])

    def test_by_voice(self):
        said = checkpoint.local(localcmd.try_local("every 5 minutes say drink water"))
        self.assertIn("drink water", said)
        checkpoint.local(localcmd.try_local("when I press control alt j type hello in notepad"))
        self.assertEqual(rules.load()[1]["trigger"]["keys"], "<ctrl>+<alt>+j")

    def test_game_mode_stops_pc_control_and_ends_with_the_game(self):
        with mock.patch.object(gamemode.gpumanager, "game_running", lambda: True):
            self.assertTrue(gamemode.active())
            self.assertEqual(pc._call("Click", {"loc": [1, 1]}).status, "refused")
        self.assertFalse(gamemode.active(), "it ends when the game closes")
        gamemode.set_on(True)  # "game mode on" by voice stays until you say
        self.assertEqual(pc._call("Click", {"loc": [1, 1]}).status, "refused")
        localcmd.try_local("game mode off")
        self.assertFalse(gamemode.active())


if __name__ == "__main__":
    unittest.main()
