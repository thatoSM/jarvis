"""Fast rules: triggers fire on the change, input goes only to the named app in front, the never-list is fixed."""
import queue
import threading
import time
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import checkpoint, config, features, gamemode, localcmd, rules, watch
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
        rules.fire(rule, time.perf_counter(), told.append, sent.append, where, **{"game": False, "cheat": False, "password": lambda: False, **check})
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

    def test_a_change_is_seen_while_an_earlier_one_is_still_being_acted_on(self):
        rules.add({"on": "colour", "at": [1, 1]}, [{"do": "alert", "value": "x"}])
        rule, todo, started, go, ran = rules.load()[0], queue.Queue(), threading.Event(), threading.Event(), []

        def slow(rule, happened, alert):
            ran.append(1)
            started.set()
            go.wait(2)
        worker = threading.Thread(target=rules._act, args=(todo, print, slow))
        worker.start()
        colours = iter([(0, 0, 0), (9, 9, 9), (0, 0, 0)])
        memory = {}
        with mock.patch.object(rules, "seen", lambda t, m, now, s=rules.seen: s(t, m, now, colour=lambda x, y: next(colours))):
            rules._check(rule, memory, todo)
            rules._check(rule, memory, todo)
            self.assertTrue(started.wait(2))
            rules._check(rule, memory, todo)  # the watcher is not held up
        self.assertEqual(todo.qsize(), 1)
        rules.stop_all()  # what is still waiting must not run
        go.set()
        todo.put(None)
        worker.join(2)
        self.assertEqual(ran, [1])

    def test_a_half_read_file_is_not_an_empty_rule_list(self):
        self.rule()
        rules._file().write_text('[{"na', encoding="utf-8")
        self.assertIsNone(rules._read())
        self.assertEqual(rules.load(), [])

    def test_by_voice(self):
        said = checkpoint.local(localcmd.try_local("every 5 minutes say drink water"))
        self.assertIn("drink water", said)
        checkpoint.local(localcmd.try_local("when I press control alt j type hello in notepad"))
        self.assertEqual(rules.load()[1]["trigger"]["keys"], "<ctrl>+<alt>+j")

    def test_game_mode_stops_pc_control_and_ends_with_the_game(self):
        with mock.patch.object(gamemode.gpumanager, "game_running", lambda: True):
            self.assertTrue(gamemode.active())
            self.assertEqual(pc._call("Click", {"loc": [1, 1]}).status, "refused")
        self.assertTrue(gamemode.active(), "after the game it asks before control comes back")
        self.assertEqual(pc._call("Click", {"loc": [1, 1]}).status, "refused")
        told = []
        with mock.patch.object(gamemode.gpumanager, "game_running", lambda: False):
            gamemode.tick(True, told.append)
            gamemode.tick(True, told.append)
        self.assertEqual(len(told), 1, "asked once")
        localcmd.try_local("game mode off")
        self.assertFalse(gamemode.active())
        gamemode.set_on(True)  # "game mode on" by voice stays until you say
        self.assertEqual(pc._call("Click", {"loc": [1, 1]}).status, "refused")
        localcmd.try_local("game mode off")
        self.assertFalse(gamemode.active())

    def test_game_mode_frees_the_graphics_card_and_takes_it_back(self):
        card = mock.Mock()
        gamemode.set_on(True)
        self.assertTrue(gamemode.tick(False, print, card))
        card.free_gpu.assert_called_once()
        gamemode.set_on(False)
        self.assertFalse(gamemode.tick(True, print, card))
        time.sleep(0.1)
        card.take_gpu.assert_called_once()

    def test_password_box_is_never_typed_into(self):
        for answer in (True, None):
            sent, told = self.fire(self.rule(name=f"p{answer}"), password=lambda a=answer: a)
            self.assertEqual(sent, [])
            self.assertIn("password", told[0])

    def test_text_fires_when_it_appears_and_in_game_mode_nothing_is_read(self):
        words = iter(["loading", "loading", "Download ready", "Download ready", "loading", None, "ready"])
        memory = {}
        trigger = {"on": "text", "area": [0, 0, 10, 10], "has": "ready"}
        got = [rules.seen(trigger, memory, i, text=lambda area: next(words)) for i in range(7)]
        self.assertEqual(got, [False, False, True, False, False, False, True])
        gamemode.set_on(True)
        self.assertIsNone(rules.area_text([0, 0, 10, 10]))

    def test_a_condition_stops_the_chain(self):
        rule = self.rule(actions=[{"do": "type", "value": "a"}, {"do": "type", "value": "b", "if": {"front": "nothing like this"}}])
        self.assertEqual([a["value"] for a in self.fire(rule)[0]], ["a"])
        self.assertFalse(rules.holds({"colour": {"at": [1, 1], "is": [255, 0, 0]}}, colour=lambda x, y: (0, 0, 0)))
        self.assertTrue(rules.holds({"text": {"has": "Ready", "area": [0, 0, 1, 1]}}, text=lambda a: "all ready"))

    def test_a_rule_changes_only_safe_settings_and_only_with_pc_control_on(self):
        timer = {"on": "timer", "seconds": 5}
        features.set_on("control", False)
        self.assertIn("turn on PC control", rules.add(timer, [{"do": "setting", "value": "volume 30"}]))
        features.set_on("control", True)
        self.addCleanup(features.set_on, "control", False)
        for risky in ("turn off wifi", "set the resolution to 800 by 600", "go to sleep mode", "lock the pc"):
            self.assertNotEqual(rules.add(timer, [{"do": "setting", "value": risky}]), "", risky)
        self.assertEqual(rules.add(timer, [{"do": "setting", "value": "volume 30"}]), "")
        changed = []
        rules.fire(rules.load()[-1], time.perf_counter(), print, setting=lambda v: changed.append(v) or "done")
        self.assertEqual(changed, ["volume 30"])

    def test_rules_can_be_edited_renamed_and_deleted_with_the_same_checks(self):
        self.rule()
        rule = rules.find("one")
        self.assertIn("Enter", rules.update(rule["name"], "x", "notepad", rule["trigger"], [{"do": "press", "value": "enter"}]))
        self.assertIn("never", rules.update(rule["name"], "x", "outlook", rule["trigger"], rule["do"]))
        self.assertEqual(rules.update(rule["name"], "greet", "notepad", {"on": "manual"}, rule["do"]), "")
        self.assertEqual(rules.load()[0]["name"], "greet")
        self.assertTrue(rules.remove("greet"))

    def test_voice_makes_colour_and_text_rules_where_the_mouse_is(self):
        with mock.patch.object(rules, "pointer", lambda: (600, 400)):
            checkpoint.local(localcmd.try_local("when the colour here changes say it changed"))
            checkpoint.local(localcmd.try_local("when the text here says ready say go"))
        colour, text = rules.load()
        self.assertEqual(colour["trigger"], {"on": "colour", "at": [600, 400]})
        self.assertEqual(text["trigger"], {"on": "text", "area": [350, 340, 500, 120], "has": "ready"})


class Watching(unittest.TestCase):
    def setUp(self):
        rules._file().unlink(missing_ok=True)
        self.addCleanup(lambda: rules._file().unlink(missing_ok=True))
        self.box = {"password": False, "name": "Text Editor"}
        self.where = NOTEPAD()

    def recorder(self):
        return watch.Recorder("notepad", where=lambda: self.where, focus=lambda: self.box, origin=lambda: (100, 50))

    def type(self, rec, text):
        for c in text:
            rec.event("char", c)

    def test_steps_become_a_rule_without_enter(self):
        rec = self.recorder()
        rec.event("click", (150, 90))
        self.type(rec, "helloo")
        rec.event("backspace")
        rec.event("enter")
        rec.event("combo", "ctrl+enter")
        rec.event("combo", "ctrl+s")
        name, why = rec.finish()
        self.assertEqual((name, why), ("steps 1", ""))
        steps = rules.load()[0]["do"]
        self.assertEqual([(s["do"], s.get("value") or s.get("at")) for s in steps], [("click", [50, 40]), ("type", "hello"), ("press", "ctrl+s")])

    def test_passwords_private_windows_and_risky_buttons_save_nothing(self):
        for box, where, kind, value in (({"password": True, "name": ""}, NOTEPAD(), "char", "x"), (None, NOTEPAD(), "char", "x"),
                                        ({"password": False, "name": "Delete"}, NOTEPAD(), "click", (1, 1)),
                                        ({"password": False, "name": "Pay now"}, NOTEPAD(), "click", (1, 1)),
                                        (self.box, ("WhatsApp - notepad", "notepad"), "char", "x")):
            self.box, self.where = {"password": False, "name": "Text Editor"}, NOTEPAD()
            rec = self.recorder()
            self.type(rec, "before")
            self.box, self.where = box, where
            rec.event(kind, value)
            name, why = rec.finish()
            self.assertIsNone(name, (box, where))
            self.assertTrue(why)
        self.assertEqual(rules.load(), [])

    def test_other_windows_are_not_recorded(self):
        rec = self.recorder()
        self.where = ("Inbox - Chrome", "chrome")
        self.type(rec, "secret")
        self.assertEqual(rec.finish()[0], None)

    def test_by_voice(self):
        features.set_on("rules", True)
        self.addCleanup(features.set_on, "rules", False)
        with mock.patch.object(watch, "start", return_value="") as start, mock.patch.object(watch, "stop", return_value=("steps 1", "")):
            self.assertIn("Watching notepad", checkpoint.local(localcmd.try_local("watch me do this in notepad")))
            start.assert_called_with("notepad")
            self.assertIn("steps 1", checkpoint.local(localcmd.try_local("stop watching")))
        self.assertIn("never record", watch.start("outlook"))


if __name__ == "__main__":
    unittest.main()
