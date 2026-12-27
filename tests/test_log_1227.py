"""Gate: the PC log of 26-27 December. Live wrote "Java" for "Jarvis" while local Whisper heard "Jarvis" on the same sound,
a sentence with his name in it cancelled the job it asked for, and he said he could not open his own app or camera."""
import unittest
from unittest import mock

import replay  # fakes first
from jarvis import appwindow, camera, config, features, heardnames, intent, localcmd, names, wordstop
from jarvis import result as res
from jarvis.tools import ALL_TOOLS, apps
from jarvis.tools.feature_tool import jarvis_feature

APPS = ["Configure Java", "About Java", "Notepad", "Spotify", "Word"]


def patch(test, obj, name, value):
    p = mock.patch.object(obj, name, value)
    p.start()
    test.addCleanup(p.stop)


class Names(unittest.TestCase):
    def setUp(self):
        patch(self, names, "_installed", APPS)

    def test_this_pcs_name_wins(self):
        for google, mine in (("Open Java.", "Open Jarvis."), ("Open Javis", "Open, Jarvis."), ("open java", "Jarvis, open Jarvis")):
            self.assertIn("jarvis", heardnames.correct(google, mine).lower(), (google, mine))
        self.assertEqual(heardnames.correct("Java", "Open Jarvis", app_name=True), "Jarvis")

    def test_java_is_still_java_when_both_heard_it(self):
        for google, mine in (("Open Java.", "Open Java."), ("Jarvis, open Java", "Jarvis, open Java."), ("open java", "")):
            self.assertEqual(heardnames.correct(google, mine), google)
        self.assertEqual(heardnames.correct("Java", "Jarvis, open Java", app_name=True), "Java")

    def test_everyday_words_are_left_alone(self):
        self.assertEqual(heardnames.correct("what is that", "what is Thato"), "what is that")
        self.assertEqual(heardnames.correct("save the world", "save the Word"), "save the world")

    def test_an_app_name_only_after_open(self):
        self.assertEqual(heardnames.correct("open the garage door", "open Spotify"), "open the garage door")  # too unlike: never a guess
        self.assertEqual(heardnames.correct("open spotty fy", "open Spotify"), "open Spotify")
        self.assertEqual(heardnames.correct("the note pads are full", "the Notepad are full"), "the note pads are full")


class OpenJarvisOnTheLine(unittest.TestCase):
    def rig(self):
        patch(self, names, "_installed", APPS)
        self.brought = []
        patch(self, appwindow, "bring_up", lambda: self.brought.append(1) or res.ok("Opening Jarvis.", "x", say="Opening Jarvis."))
        r = replay.Replay(self)
        self.searched = []
        r.tool(apps.windows_search, "windows_search")
        patch(self, apps, "_check_app", lambda name: None)
        return r

    def test_the_models_java_becomes_jarvis_and_brings_the_app_up(self):
        r = self.rig()
        r.hears("Open Java.", whisper="Open Jarvis.")
        r.calls("windows_search", query="Java")
        self.assertEqual(self.brought, [1])

    def test_the_pcs_own_command_waits_for_the_second_hearing(self):
        r = self.rig()
        r.s.local_matcher, r.s.local_handler = localcmd.plain, localcmd.try_plain
        patch(self, features, "on", lambda name: name == "app")
        r.hears("Open Javis.", whisper="Open Jarvis.")
        r.s._local_due(r.c, r.p, r.t, r.lines.append)  # the main loop asks again once this PC has listened
        self.assertEqual(self.brought, [1])
        self.assertTrue(r.c.claimed)


class HisNameInASentence(unittest.TestCase):
    def test_is_not_a_stop(self):  # 07:50:24: it cancelled the camera_look the same sentence asked for
        for text in ("Open, Jarvis.", "Jarvis, what's on the camera?", "Open Jarvis"):
            self.assertIsNone(wordstop.decide(text), text)

    def test_his_name_alone_or_a_stop_still_is(self):
        for text in ("Jarvis!", "hey jarvis", "Jarvis, stop", "okay Jarvis", "stop", "Jarvis, cancel that"):
            self.assertIsNotNone(wordstop.decide(text), text)


class HeKnowsHisFeatures(unittest.TestCase):
    def test_every_feature_is_in_the_models_prompt(self):
        self.assertEqual(set(features.ABOUT), set(features.FEATURES))
        prompt = config.system_prompt()
        for label, _, _ in features.FEATURES.values():
            self.assertIn(label, prompt)
        self.assertIn("Camera button", prompt)
        self.assertNotIn("jarvis_feature", config.system_prompt(local=True))
        self.assertIn(jarvis_feature, ALL_TOOLS)

    def ask(self, words):
        intent.set_user_text(words)
        self.addCleanup(intent.set_user_text, None)

    def test_the_camera_can_be_turned_on_but_only_by_your_words(self):
        on = []
        patch(self, camera, "turn_on", lambda: on.append(1) or res.ok("The camera is on.", "x"))
        patch(self, features, "on", lambda name: False)
        self.ask("what does this page say")
        jarvis_feature("camera", True)
        jarvis_feature("phone", True)
        self.assertEqual(on, [])
        self.ask("open the camera in the Jarvis app")
        jarvis_feature("camera", True)
        self.assertEqual(on, [1])

    def test_open_the_camera_in_the_app_needs_no_model(self):
        done = []
        patch(self, camera, "turn_on", lambda: done.append("camera") or res.ok("The camera is on.", "x"))
        patch(self, appwindow, "bring_up", lambda: done.append("app"))
        patch(self, features, "on", lambda name: name == "app")
        self.assertIsNotNone(localcmd.try_plain("Open the camera in the Jarvis app."))
        self.assertEqual(done, ["camera", "app"])


if __name__ == "__main__":
    unittest.main()
