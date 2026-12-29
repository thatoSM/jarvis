"""27 Dec 11:50-12:03. Talking over him did nothing with SPEAKER_VERIFY=0, the goodbye question had a deadline Google refuses,
camera questions hung on a second photo request, only a bare yes or no counted, and every answer waited 1.1 s."""
import json
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

import numpy as np

import test_commands  # noqa: F401  (installs the offline fakes)
from test_live import FakeConnect, FakeSession, content, make, msg, said
from test_talk_over import Loud, Player, block
from jarvis import brain, camsight, config, confirm, conversation, echo, live, main
from jarvis.tools import camera_tool


class TalkingOverHim(unittest.TestCase):
    def microphone(self, headset, played=True):
        """One conversation with the speaker lock off: what the microphone was given to work with."""
        seen = {}

        class Mic:
            def __init__(self, mic, muted=None, gain=True, talking=None, echo=None):
                seen["echo"], self.echo = echo, echo

            def start(self, on_chunk):
                seen["on_chunk"] = on_chunk
                on_chunk(b"\1\0" * 160)

            def stop(self):
                pass

        s, _ = make(FakeSession([[msg(server_content=content(input_transcription=said("hello"))),
                                  msg(server_content=content(turn_complete=True))]]))
        s._source_factory, s.echo_factory = None, lambda: echo.talk_over(Loud())
        with mock.patch.object(live, "MicSource", Mic), mock.patch.object(config, "HEADSET", headset), \
             mock.patch.object(config, "LIVE_FOLLOWUP_SECONDS", 0.2), mock.patch.object(config, "LIVE_NO_SPEECH_SECONDS", 0.5), \
             mock.patch.object(config, "GEMINI_API_KEY", "fake"), mock.patch.object(live.speakerid, "current", lambda: None):
            s.converse(None, say=lambda *_: None)
        return seen["echo"]

    def test_headphones_and_no_voiceprint_shut_the_mic_while_he_talks(self):
        self.assertIsNone(self.microphone("1"))  # a video in the room stopped him 14 times on 27 December

    def test_talk_over_mine_lets_only_a_voice_as_loud_as_yours_through(self):
        with mock.patch.object(config, "TALK_OVER_MINE", True):
            self.assertTrue(self.microphone("1").own_only)

    def test_talk_over_asked_for_keeps_the_mic_open(self):
        with mock.patch.object(config, "TALK_OVER", True):
            self.assertTrue(self.microphone("1").headphones)

    def test_on_speakers_without_a_voiceprint_the_mic_stays_shut(self):
        self.assertIsNone(self.microphone("0"))

    def test_your_voice_marks_a_stop_after_0_4_s_and_a_cough_does_not(self):
        talk = echo.TalkOver(Loud(), canceller=lambda far, near: near)
        talk.feed(block(9000), True)  # 128 ms
        talk.feed(block(10), True)
        self.assertFalse(talk.cut_now)
        marks = []
        for _ in range(5):
            talk.feed(block(9000), True)
            marks.append(talk.cut_now)
        self.assertEqual(marks, [False, False, False, True, True])

    def test_the_stop_clears_what_he_is_saying(self):
        session = live.LiveSession(connect=None, models=["m"], clock=lambda: 100.0)
        convo, player = live._Convo(lambda: 100.0), Player()
        session._cut_by_voice(convo, player, lambda *_: None)
        self.assertEqual(player.cleared, 1)


class GoodbyeDeadline(unittest.TestCase):
    def test_the_question_is_given_at_least_10_seconds(self):
        options = []

        class Client:
            def __init__(self, **kw):
                options.append(kw["http_options"])
                self.models = NS(generate_content=lambda **kw: NS(text="yes"))

        with mock.patch.object(brain.genai, "Client", Client), mock.patch.object(brain.types, "HttpOptions", lambda **kw: NS(**kw), create=True), \
             mock.patch.object(brain.types, "GenerateContentConfig", lambda **kw: NS(**kw), create=True), \
             mock.patch.object(brain.types, "ThinkingConfig", lambda **kw: NS(**kw), create=True):
            one = brain.GeminiBrain.__new__(brain.GeminiBrain)
            self.assertIs(one.is_ending("bye"), True)
        self.assertGreaterEqual(options[0].timeout, 10_000)


class AnyWording(unittest.TestCase):
    def tearDown(self):
        confirm.set_judge(None)

    def test_a_sentence_is_judged_and_a_plain_word_is_not(self):
        asked = []
        confirm.set_judge(lambda q, a: asked.append(a) or ("leave" not in a))
        self.assertIs(confirm.meaning("Close it?", "yes please"), True)
        self.assertIs(confirm.meaning("Close it?", "No"), False)
        self.assertEqual(asked, [])
        self.assertIs(confirm.meaning("Close it?", "please leave that one open for me, I am still busy with it"), False)
        self.assertIs(confirm.meaning("Close it?", "no problem, that window can go"), True)
        self.assertIs(confirm.meaning("Close it?", "absolutely, that is exactly what I want you to do now"), True)

    def test_with_nobody_to_ask_the_words_decide(self):
        confirm.set_judge(lambda q, a: (_ for _ in ()).throw(OSError("offline")))
        self.assertIs(confirm.meaning("Close it?", "no thank you, not now"), False)
        self.assertIsNone(confirm.meaning("Close it?", "the kettle is boiling"))

    def test_the_spoken_question_takes_the_first_sentence(self):
        confirm.set_judge(lambda q, a: False)
        heard = iter(["I just told you in the sentence that I don't want it closed"])
        ask = main.voice_confirmer(lambda *a: np.ones(16000), NS(transcribe=lambda audio: next(heard)), None)
        with mock.patch.object(main.speakerid, "current", lambda: None), mock.patch.object(config, "SPEAKER_VERIFY", False):
            self.assertFalse(ask("Close Notepad?"))


class CameraUsesTheLiveView(unittest.TestCase):
    def look(self, can_see):
        confirm.begin_turn("what is on the camera")  # an earlier test's words about the screen must not stay
        asked = []
        sight = NS(watching=True, asked=lambda: asked.append(1), can_see=lambda: can_see)
        photos = []
        with mock.patch.object(camsight, "current", lambda: sight), mock.patch.object(camera_tool.camera, "installed", lambda: True), \
             mock.patch.object(camera_tool.camera, "holder", lambda: None), \
             mock.patch.object(camera_tool.camera, "status", lambda: {"on": True, "error": ""}), \
             mock.patch.object(camera_tool.camera, "live_state", lambda: {"paused": ""}), \
             mock.patch.object(camera_tool.camera, "picture", lambda **kw: b"jpg"), \
             mock.patch.object(camera_tool, "_ask", lambda *a: photos.append(1) or "A desk."):
            sight.watching = can_see
            result = camera_tool.camera_look("what is on the camera")
        return result, asked, photos

    def test_no_photo_request_while_he_is_watching(self):
        result, asked, photos = self.look(True)
        self.assertEqual((asked, photos), ([1], []))
        self.assertIn("newest picture", str(result))

    def test_a_photo_when_the_live_view_is_not_there(self):
        _result, _asked, photos = self.look(False)
        self.assertEqual(photos, [1])


class TheWaitBeforeHisAnswer(unittest.TestCase):
    def grace(self, words):
        session = live.LiveSession.__new__(live.LiveSession)
        convo = live._Convo(time.monotonic)
        convo.user_text = words
        return session._grace(convo)

    def test_short_after_a_finished_sentence_only(self):
        for words in ("What's on the camera?", "Open Notepad.", "Turn it on."):
            self.assertEqual(self.grace(words), config.LIVE_DONE_GRACE, words)
        for words in ("Open YouTube and", "My move is", "So...", ""):
            self.assertEqual(self.grace(words), config.LIVE_PAUSE_GRACE, words)
        self.assertEqual(self.grace("I want you to open the."), live.OPEN_GRACE)  # no sentence ends on "the": longer still


if __name__ == "__main__":
    unittest.main()
