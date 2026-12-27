"""Gate: the PC log of 26-27 December. Live wrote "Java" for "Jarvis" while local Whisper heard "Jarvis" on the same sound,
a sentence with his name in it cancelled the job it asked for, and he said he could not open his own app or camera."""
import asyncio
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import replay  # fakes first
from jarvis import appwindow, camera, config, conversation, features, heardnames, intent, live, localcmd, names, wordstop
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


LEAVE_IT = "I'll leave it as it is because it's going to automatically turn itself on at 6:00"


class Goodbyes(unittest.TestCase):
    """After each of your sentences the brain is asked one question. The model's own answers are scripted here; how good
    they are is measured by the Goodbyes workflow with the real offline model."""

    def turn(self, r, words, reply="Okay.", tool=None):
        r.recv(said=words)
        r.settle()
        if tool:
            r.fake(tool)
            r.calls(tool)
        r.recv(text=reply, data=b"\x01\x01" * 100)
        r.recv(turn_complete=True)

    def rig(self, verdict):
        self.asked = []
        r = replay.Replay(self)
        r.s.judge = lambda words, history: self.asked.append((words, history)) or verdict
        return r

    def test_yes_ends_it_without_the_model_calling_any_tool(self):
        r = self.rig(True)
        self.turn(r, "cool, nothing else from me")
        self.assertTrue(r.c.ending)

    def test_the_question_gets_the_last_turns(self):
        r = self.rig(False)
        self.turn(r, "what is the capital of Lesotho", "Maseru.")
        self.turn(r, "thanks")
        self.assertEqual(self.asked[-1], ("thanks", [("user", "what is the capital of Lesotho"), ("model", "Maseru.")]))

    def test_no_beats_the_models_end_call_at_16_18_on_26_december(self):
        r = self.rig(False)
        r.recv(said=LEAVE_IT)
        r.settle()
        r.calls("conversation_control", action="end")
        self.assertTrue(r.c.ending)
        r.recv(text="Okay.", data=b"\x01\x01" * 100)
        r.recv(turn_complete=True)
        self.assertFalse(r.c.ending)

    def test_nobody_to_ask_leaves_what_the_model_did(self):
        r = self.rig(None)
        r.recv(said="goodbye then")
        r.settle()
        r.calls("conversation_control", action="end")
        r.recv(turn_complete=True)
        self.assertTrue(r.c.ending)

    def test_a_job_is_never_a_goodbye(self):
        r = self.rig(True)
        self.turn(r, "open Notepad", tool="open_app_fake")
        self.assertEqual(self.asked, [])
        self.assertFalse(r.c.ending)

    def test_the_typed_path_waits_for_the_answer(self):
        conversation.begin_reply()
        conversation.judge(lambda: True)
        self.assertTrue(conversation.take_ended())
        conversation.judge(lambda: False)
        conversation.end_conversation()
        self.assertFalse(conversation.take_ended())
        self.assertEqual((conversation.yes_or_no("Yes."), conversation.yes_or_no("no"), conversation.yes_or_no("maybe")), (True, False, None))


class AfterAReconnectAt0752(unittest.TestCase):
    """27 December 07:52: the line was replaced while you were silent, and he said "I'm still here" until the time limit."""

    def test_what_the_new_line_says_to_silence_is_not_played(self):
        r = replay.Replay(self)

        async def opened(*_a, **_k):
            return NS(__aexit__=gone), r.c.session

        async def gone(*_a):
            pass
        patch(self, r.s, "_open", opened)
        patch(self, live, "live_config", lambda *a, **k: None)
        r.c.cm, r.c.handle, r.c.lost = NS(__aexit__=gone), "token", "go_away"
        r.s.transcribe = lambda audio: ""  # a noise: no words in it
        r.c.spoke_at = r.t
        r.s._sent.append(bytes(3200))
        asyncio.run(r.s._reconnect(r.c, NS(), r.lines.append))
        self.assertEqual(r.c.again, [], "a noise is not sent again")
        self.assertTrue(r.c.mute)
        r.recv(text="I'm still here.", data=b"\x07\x07" * 100)
        r.recv(turn_complete=True)
        self.assertEqual(r.p.queue, [])
        r.recv(said="what time is it")
        r.settle()
        r.recv(text="Nine.", data=b"\x08\x08" * 100)
        r.recv(turn_complete=True)
        self.assertTrue(r.p.queue, "your own words are answered again")


if __name__ == "__main__":
    unittest.main()
