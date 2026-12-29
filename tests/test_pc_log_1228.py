"""The PC test of 28 December, 15:22-15:28 (logs/jarvis.log), line by line."""
import time
import unittest
from unittest import mock

from jarvis import config, confirm, fastpc, features, live, request
from jarvis import result as res
from jarvis.tools import feature_tool, pc, system


class TryAgainIsYourOwnRequest(unittest.TestCase):
    """15:25:40 'Try again' was refused: only the user's own words turn on the camera."""

    def switch(self, words, before=""):
        confirm.begin_turn(words)
        confirm.current().before = before
        with mock.patch.object(features, "_set", lambda *a: res.ok("Camera on.", "it is on")):
            return res.of(feature_tool.jarvis_feature("camera", True))

    def test_go_ahead_words_carry_your_request(self):
        for words in ("Try again.", "Yes.", "Do it.", "Okay, try again please"):
            self.assertTrue(request.only_go_ahead(words), words)
            self.assertEqual(self.switch(words, "Open the camera.").status, res.OK, words)
        self.assertEqual(self.switch("Yes.", "What is on this page?").status, res.REFUSED)  # not words of yours about it
        self.assertEqual(self.switch("Try again.").status, res.REFUSED)
        self.assertFalse(request.only_go_ahead("Yes, but close the other one"))


class TheCameraDeadEndOf27December(unittest.TestCase):
    """09:49 'See what I see' refused, 09:50 'Turn it on' refused."""

    def switch(self, words):
        confirm.begin_turn(words)
        with mock.patch.object(features, "_set", lambda *a: res.ok("Camera on.", "it is on")):
            return res.of(feature_tool.jarvis_feature("camera", True)).status

    def test_see_what_i_see_turns_it_on(self):
        feature_tool._told.clear()
        self.assertEqual(self.switch("See what I see."), res.OK)

    def test_turn_it_on_after_he_told_you_to_say_it(self):
        feature_tool._told.clear()
        self.assertEqual(self.switch("Turn it on."), res.REFUSED)  # nothing was said about a camera yet
        self.assertEqual(self.switch("Turn it on."), res.OK)
        feature_tool._told.clear()
        self.assertEqual(self.switch("Read me this page."), res.REFUSED)
        self.assertEqual(self.switch("The camera setting is on the page, turn everything on please now."), res.OK)  # you named it


class AskedForWordsAreNotEcho(unittest.TestCase):
    """15:25:58 'Turn on the camera.' was dropped as his own voice, ten seconds after he stopped."""

    def test_a_phrase_he_asked_you_to_say(self):
        now = [100.0]
        session = live.LiveSession(clock=lambda: now[0])
        session._said.append((99.0, "say turn on the camera and i will"))
        session._last_audio_end = 90.0
        self.assertFalse(session.is_echo("Turn on the camera."))
        self.assertTrue(session.is_echo("and i will"))
        session._last_audio_end = 99.9  # he has only just stopped: that can still be his own voice
        self.assertTrue(session.is_echo("Turn on the camera."))


class TheCloseQuestion(unittest.TestCase):
    """15:23:40 'Notepad.' was taken as no; 15:23:31 'I may have misheard you'; 15:24:22 nothing said about unsaved text."""

    def test_repeating_the_thing_is_not_a_no(self):
        judge = mock.Mock(return_value=False)
        with mock.patch.object(confirm, "_judge", judge):
            self.assertIsNone(confirm.meaning("Close notepad?", "Notepad."))
        judge.assert_not_called()

    def test_no_misheard_when_a_hearing_names_what_is_asked(self):
        asked = []
        confirm.begin_turn("Close Notepad.")
        with mock.patch.object(confirm, "_confirmer", lambda q: asked.append(q) or True), \
             mock.patch.object(confirm, "_second_opinion", lambda: "Thank you very much for watching"):
            confirm.current().turn_open = True
            confirm.permission("Close notepad?")
        self.assertEqual(asked, ["Close notepad?"])

    def test_the_question_says_the_text_is_not_saved(self):
        with mock.patch.dict(system._unsaved, {"notepad.exe": "I cannot confirm that its text is saved in a file."}), \
             mock.patch.dict(system.actions.ACTIONS["close_program"], {"ask": lambda *_: "Close notepad?"}), \
             mock.patch.object(system.savecheck, "WHY", "I cannot confirm that its text is saved in a file."):
            self.assertEqual(system._question("close_program", "notepad.exe"), "Close notepad, although its text is not saved?")


class SlowUiAutomation(unittest.TestCase):
    """15:22:54 'type window: screen 12.46 s [checked by UI Automation]'."""

    def tearDown(self):
        fastpc._slow_until = float("-inf")

    def test_a_look_that_does_not_answer_is_left_after_the_limit(self):
        began = time.monotonic()
        with mock.patch.object(fastpc, "_ready", lambda: True), mock.patch.object(fastpc, "FIELD_LIMIT", 0.2), \
             mock.patch.object(fastpc, "_read_field", lambda *_: time.sleep(2) or {"text": "hello"}):
            self.assertIsNone(fastpc.field())
            self.assertIsNone(fastpc.field())  # not asked again for a while
        self.assertLess(time.monotonic() - began, 1.0)

    def test_the_picture_never_counts_as_the_words_read_back(self):
        fastpc._slow_until = time.monotonic() + 60
        with mock.patch.object(pc, "wait_for_change", lambda *_: True):
            out = res.of(pc._not_shown("picture", "no"))
        self.assertEqual((out.status, out.reason), (res.UNCONFIRMED, "seen_not_read"))


class OneBoxNeedsNoName(unittest.TestCase):
    """15:22:33 the first pc_steps was refused: a type step had no box name."""

    def test_parsing(self):
        for line in ("type hello", "type: hello"):
            self.assertEqual(pc._parse_step(line), ("type", {"name": "", "text": "hello"}), line)
        self.assertEqual(pc._parse_step("type Search: hi"), ("type", {"name": "Search", "text": "hi"}))


class LooksAgainByHimself(unittest.TestCase):
    """15:26:56 'I did not get a look through the camera. Please ask me again.'"""

    def test_he_looks_and_answers(self):
        import asyncio
        session = live.LiveSession(clock=lambda: 100.0)
        convo = live._Convo(lambda: 100.0)
        convo.user_text = "Now what do you see?"
        convo.request = request.Request(convo.user_text)
        convo.owed, convo.promise_due = (live._LOOK_THROUGH, live.NOT_SEEN, "the camera was not looked through"), 0.0
        session.tools["camera_look"] = lambda question: res.ok("A mouse on a red mat.", "one picture")
        player = mock.Mock(busy=lambda: False)

        async def go():
            await session._promise_overdue(convo, player, 100.0, lambda *_: None)
            await asyncio.gather(*convo.checks)
        asyncio.run(go())
        self.assertEqual(convo.truth, "A mouse on a red mat.")


class NoWebcam(unittest.TestCase):
    def test_it_says_no_webcam_was_found(self):
        from pathlib import Path
        self.assertIn("I found no webcam I could open. Is it plugged in", Path("jarvis/camera.py").read_text(encoding="utf-8"))


class JustWaiting(unittest.TestCase):
    def test_a_wait_with_nothing_named_is_not_a_failure(self):
        from jarvis import result as res
        from jarvis.tools import pc
        with mock.patch.object(pc.time, "sleep") as sleep:
            done = res.of(pc.pc_wait_for(seconds=5, web_page=True))
        self.assertEqual(done.status, res.OK)
        sleep.assert_called_once_with(5)


if __name__ == "__main__":
    unittest.main()
