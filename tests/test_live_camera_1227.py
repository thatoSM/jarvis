"""27 Dec 10:07-10:08: "what's on the camera?" got one camera_look. Then "what do you see" / "now what do you see" three times:
"the feed hasn't changed, still the wallpaper", with no new picture, while the camera pointed at the bed. camera_watch was never
called. (Named after test_live so it runs after test_commands, which swaps in a fake Gemini library.)"""
import time
import unittest
from unittest import mock

from tests.test_live import FakeSession, content, msg, make, said  # noqa: E402
from tests.test_live_camera import HAND, STILL, Base  # noqa: E402

from jarvis import camera, camsight, config, features, live, screenread  # noqa: E402
from jarvis import result as res  # noqa: E402
from jarvis.tools import camera_tool  # noqa: E402

ASKED = ["what's on the camera?", "what do you see", "now what do you see", "Now what do you see?"]


def camera_on():
    features.set_on("camera", True)
    camera._flag().parent.mkdir(parents=True, exist_ok=True)
    camera._flag().write_text("on")
    camera._status(gesture="")


class At1007(Base):
    def setUp(self):
        super().setUp()
        self.now, self.view, self.sent = 100.0, STILL, []
        self.sight = camsight.CamSight(self.sent.append, frame=lambda: self.view, title=lambda: "Notepad",
                                       clock=lambda: self.now, say=lambda *_: None)
        patch = mock.patch.object(camera, "turn_on", lambda: (camera_on(), res.ok("The camera is on.", "a picture arrived"))[1])
        patch.start()
        self.addCleanup(patch.stop)

    def look(self, seconds):
        for _ in range(round(seconds * 10)):
            camera._status(gesture="")
            self.sight.tick()
            self.now += 0.1

    def test_every_one_of_the_lines_is_a_camera_question(self):
        for words in ASKED:
            self.assertTrue(camsight.asks_camera(words), words)
        for words in ("what do you see on my screen", "turn off the camera", "what time is it"):
            self.assertFalse(camsight.asks_camera(words), words)

    def test_the_question_turns_watching_on_and_a_picture_goes_at_once(self):
        camera_on()
        self.sight.asked()
        self.assertTrue(self.sight.watching)
        self.assertEqual(self.sight.tick(), "sent")
        self.assertTrue(self.sight.can_see())

    def test_the_move_to_the_bed_arrives_in_well_under_a_second(self):
        camera_on()
        self.sight.asked()
        self.look(5.0)
        before, self.view = len(self.sent), HAND
        self.look(0.4)
        self.assertEqual((len(self.sent) - before, self.sent[-1]), (1, HAND))

    def test_after_a_lot_of_movement_the_still_view_still_arrives_at_once(self):
        camera_on()
        self.sight.asked()
        for i in range(60):  # six seconds of swinging the camera about
            self.view = HAND if (i // 2) % 2 else STILL
            self.look(0.1)
        self.assertLessEqual(len(self.sent), 10)  # about one a second, not ten
        self.view = HAND if self.sent[-1] == STILL else STILL
        self.look(0.4)
        self.assertEqual(self.sent[-1], self.view)

    def test_a_still_view_is_never_older_than_about_a_second(self):
        camera_on()
        self.sight.asked()
        for _ in range(100):
            self.look(0.1)
            self.assertTrue(self.sight.can_see())

    def test_the_live_line_asks_the_camera_itself(self):
        camera_on()
        asked = []
        self.sight.asked = lambda: asked.append(1)
        session = live.LiveSession.__new__(live.LiveSession)
        convo = live._Convo(time.monotonic)
        convo.camera = self.sight
        for words in ASKED[1:]:
            convo.user_text, convo.camera_asked = words, False
            session._look_now(convo, print)
        time.sleep(0.2)
        self.assertEqual(len(asked), 3)
        self.assertTrue(session._blind(convo))  # nothing has been sent: he may not describe it

    def test_an_old_picture_is_not_described(self):
        camera_on()
        camera.picture_file().write_bytes(STILL)
        import os
        os.utime(camera.picture_file(), (time.time() - 30, time.time() - 30))
        with mock.patch.object(camera_tool, "_ask", lambda *a: self.fail("an old picture was read")):
            self.assertEqual(camera_tool.camera_look("what do you see").status, res.FAILED)

    def test_a_typed_or_offline_question_takes_a_new_picture_each_time(self):
        camera_on()
        with mock.patch.object(camera_tool, "camera_look", lambda q: res.ok("A bed.", "one picture")):
            for words in ASKED:
                self.assertEqual(screenread.answer(None, words), "A bed.")


class FromTheFirstWord(Base):
    """"live camera watching starts at the beginning of every online conversation by itself" (27 Dec 10:15)."""

    def converse(self, camera_is_on):
        video = []

        class Video(FakeSession):
            async def send_realtime_input(self, audio=None, video=None, text=None, **_):
                if video is not None:
                    seen.append(video)
                elif audio is not None:
                    self.sent_audio.append(audio)
        seen = video
        session = Video([[msg(server_content=content(input_transcription=said("hello"))), 0.6,
                          msg(server_content=content(turn_complete=True))]])
        made = []

        def factory(send, notify):
            made.append(camsight.CamSight(send, notify=notify, frame=lambda: STILL, title=lambda: "Notepad", say=lambda *_: None))
            return made[0]
        s, _ = make(session, tools=[camera_tool.camera_watch])
        s.camera_factory = factory
        if camera_is_on:
            camera_on()

        def turn_on():
            camera_on()
            return res.ok("The camera is on.", "a picture arrived")

        def status(now=None):
            return {"on": camera_is_on, "gesture": "", "error": ""}
        with mock.patch.object(camera, "turn_on", turn_on), mock.patch.object(camera, "status", status), \
                mock.patch.object(config, "FOLLOWUP_SECONDS", 0.3), mock.patch.object(config, "CAMERA_SIGHT_SILENCE", 30.0), \
                mock.patch.object(config, "GEMINI_API_KEY", "fake"):
            began = time.monotonic()
            s.converse(None, say=lambda *_: None)
        return video, made[0], time.monotonic() - began

    def test_pictures_go_without_being_asked_for_and_stop_with_the_conversation(self):
        video, watcher, took = self.converse(True)
        self.assertTrue(video)
        self.assertFalse(watcher.watching)
        self.assertLess(took, 15)  # a watch he started himself does not hold the line open for a minute
        self.assertTrue(features.on("camera"))  # the camera was on before: it stays on

    def test_nothing_with_the_camera_off(self):
        self.assertEqual(self.converse(False)[0], [])

    def test_a_pc_tasks_screen_goes_first_until_you_ask_about_the_camera(self):
        sent = []
        sight = camsight.CamSight(sent.append, frame=lambda: STILL, title=lambda: "Notepad", say=lambda *_: None)
        with mock.patch.object(camera, "turn_on", lambda: (camera_on(), res.ok("on", "on"))[1]):
            camera_on()
            sight.start_by_itself()
            sight.screen_busy = lambda: True
            sight.tick()  # the first picture
            sight._next = 0.0
            self.assertEqual(sight.tick(), "quiet")
            sight.asked()
            self.assertEqual(sight.tick(), "sent")
        sight.turn_off()


class TheScreenToo(unittest.TestCase):
    def test_a_screen_question_sends_a_new_screen_picture(self):
        from jarvis import sight
        sent = []
        watcher = sight.Sight(sent.append, lambda: False, grab=lambda: (b"now", None), title=lambda: "Notepad", say=lambda *_: None)
        self.assertTrue(watcher.look_now())
        self.assertEqual(sent, [b"now"])


if __name__ == "__main__":
    unittest.main()
