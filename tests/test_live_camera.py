"""Live camera sight with a fake camera: one picture a second, early ones on a big change, never to disk, paused on games
and password pages, off by voice / stop / silence, and the camera program publishing to shared memory only.
(Named after test_live so it runs after test_commands, which swaps in a fake Gemini library.)"""
import io
import os
import sys
import tempfile
import time
import types as pytypes
import unittest
import uuid
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "camsight.db")

import numpy as np  # noqa: E402
from PIL import Image, ImageDraw  # noqa: E402

from jarvis import camera, camsight, config, features, gamemode, live, rules, stopflag  # noqa: E402
from jarvis import result as res  # noqa: E402
from jarvis.tools import camera_tool  # noqa: E402
from tests.test_live import FakeSession, content, msg, make, said  # noqa: E402
from tests.test_live_interrupt import fc, tool_call  # noqa: E402


def jpeg(box=None):
    image = Image.new("RGB", (768, 768), (90, 90, 90))
    if box:
        ImageDraw.Draw(image).rectangle(box, fill="white")
    out = io.BytesIO()
    image.save(out, "JPEG")
    return out.getvalue()


STILL, HAND = jpeg(), jpeg((100, 100, 320, 420))


class Base(unittest.TestCase):
    def setUp(self):
        for patch in (mock.patch.object(camera, "FRAME_NAME", "jarvis-test-" + uuid.uuid4().hex[:12]),
                      mock.patch.object(camera, "installed", lambda: True),
                      mock.patch.object(gamemode, "active", lambda: False)):
            patch.start()
            self.addCleanup(patch.stop)
        self.clean()
        self.addCleanup(self.clean)
        stopflag.clear()

    def clean(self):
        for name in ("features.json", "camera.on", "camera.json", "camera.jpg", "camera.live"):
            (config.DATA_DIR / name).unlink(missing_ok=True)
        camsight.set_current(None)


class Watching(Base):
    def setUp(self):
        super().setUp()
        self.now, self.picture, self.title, self.sent, self.lines = 100.0, STILL, "Notepad", [], []
        self.sight = camsight.CamSight(self.sent.append, notify=self.lines.append, frame=lambda: self.picture,
                                       title=lambda: self.title, clock=lambda: self.now, say=lambda *_: None)

        def turn_on():
            features.set_on("camera", True)
            (config.DATA_DIR / "camera.on").write_text("on")
            camera._status(gesture="")
            return res.ok("The camera is on.", "a picture arrived")
        patch = mock.patch.object(camera, "turn_on", turn_on)
        patch.start()
        self.addCleanup(patch.stop)

    def run_for(self, seconds, pictures=(STILL,)):
        """Ten looks a second, like the real thread."""
        for i in range(round(seconds * 10)):
            self.picture = pictures[i % len(pictures)]
            camera._status(gesture="")
            self.sight.tick()
            self.now += 0.1

    def test_nothing_is_sent_until_asked_then_one_a_second(self):
        self.run_for(2)
        self.assertEqual(self.sent, [])
        self.assertFalse(res.bad(self.sight.turn_on()))
        self.run_for(10)
        self.assertIn(len(self.sent), (10, 11))

    def test_a_big_change_is_sent_at_once_and_the_average_stays_at_one(self):
        self.sight.turn_on()
        self.run_for(0.5)
        self.assertEqual(len(self.sent), 1)
        self.picture = HAND
        self.assertEqual(self.sight.tick(), "sent")  # half a second early
        self.run_for(20, (STILL, HAND))  # something moving all the time
        self.assertLessEqual(len(self.sent), 20.5 + 2)

    def test_pauses_in_a_game_and_on_password_and_bank_pages_but_not_on_chess(self):
        self.sight.turn_on()
        for title in ("FNB Online Banking - Chrome", "Sign in - Google Accounts"):
            self.title = title
            self.assertEqual(self.sight.tick(), "paused")
            self.assertTrue(camera.live_state()["paused"])
        with mock.patch.object(gamemode, "active", lambda: True):
            self.title = "Notepad"
            self.assertEqual(self.sight.tick(), "paused")
        self.assertEqual(self.sent, [])
        self.title = "Play Chess Online - Chess.com"
        self.assertEqual(self.sight.tick(), "sent")

    def test_off_by_voice_puts_the_camera_back_as_it_was(self):
        self.sight.turn_on()
        camsight.set_current(self.sight)
        self.assertEqual(str(camera_tool.camera_watch(False)), "I have stopped watching.")
        self.assertFalse(features.on("camera"))
        self.assertIsNone(camera.live_state())
        self.run_for(2)
        self.assertEqual(self.sent, [])

    def test_the_watch_me_words_stop_the_camera_too(self):
        self.sight.turn_on()
        camsight.set_current(self.sight)
        rules._stop_watching(None)
        self.assertFalse(self.sight.watching)

    def test_stop_and_the_camera_switch_end_it(self):
        self.sight.turn_on()
        stopflag.request_stop("you said stop", time.monotonic() + 1)
        self.assertEqual(self.sight.tick(), "off")
        stopflag.clear()
        self.sight.turn_on()
        features.set_on("camera", False)
        self.assertEqual(self.sight.tick(), "off")

    def test_a_busy_webcam_is_named(self):
        self.sight.turn_on()
        camera._status(error="Close Zoom, it is holding the webcam")
        self.assertEqual(self.sight.tick(), "off")
        self.assertEqual(self.lines, ["Close Zoom, it is holding the webcam."])
        busy = res.failed("Close Zoom, it is holding the webcam.", "camera_busy")
        with mock.patch.object(camera, "turn_on", lambda: busy):
            self.assertIn("Zoom", str(self.sight.turn_on()))
        self.assertFalse(self.sight.watching)
        self.assertIsNone(camera.live_state())

    def test_without_a_live_line_it_says_it_cannot(self):
        self.assertTrue(res.bad(camera_tool.camera_watch(True)))


class FakeCapture:
    """A fake webcam: gives pictures until the flag is removed."""
    reads = 0

    def __init__(self, *args):
        self.seen = []

    def set(self, *args):
        pass

    def isOpened(self):
        return True

    def read(self):
        FakeCapture.reads += 1
        if FakeCapture.reads > 1:  # the first round has published: look, then switch the camera off
            FakeCapture.published = camera.read_frame()
            FakeCapture.on_disk = camera.picture_file().exists()
            camera._flag().unlink()
        return True, np.zeros((720, 1280, 3), dtype=np.uint8)

    def release(self):
        pass


class CameraProgram(Base):
    def run_program(self):
        cv2 = pytypes.SimpleNamespace(VideoCapture=FakeCapture, CAP_ANY=0, CAP_DSHOW=0, CAP_PROP_FRAME_WIDTH=3,
                                      CAP_PROP_FRAME_HEIGHT=4)
        recognizer = mock.MagicMock()
        vision = mock.MagicMock()
        vision.GestureRecognizer.create_from_options.return_value = recognizer
        python = pytypes.SimpleNamespace(BaseOptions=mock.MagicMock(), vision=vision)
        fakes = {"cv2": cv2, "mediapipe": mock.MagicMock(), "mediapipe.tasks": mock.MagicMock(), "mediapipe.tasks.python": python}
        FakeCapture.reads, FakeCapture.published, FakeCapture.on_disk = 0, b"", True
        camera._flag().parent.mkdir(parents=True, exist_ok=True)
        camera._flag().write_text("on")
        with mock.patch.dict(sys.modules, fakes), mock.patch.object(sys, "platform", "linux"), \
                mock.patch.object(camera, "model_file", lambda: mock.MagicMock()), mock.patch.object(camera, "holder", lambda: ""):
            self.assertEqual(camera.main(), 0)
        return recognizer

    def test_while_watched_it_publishes_768_square_in_memory_only_and_reads_no_hand_signs(self):
        camera.set_live()
        recognizer = self.run_program()
        self.assertEqual(Image.open(io.BytesIO(FakeCapture.published)).size, (768, 768))
        self.assertFalse(FakeCapture.on_disk)
        recognizer.recognize_for_video.assert_not_called()
        self.assertEqual(camera.read_frame(), b"")  # gone with the program


class OnTheLiveLine(Base):
    def test_asked_by_voice_the_pictures_go_to_gemini_and_the_end_of_the_line_turns_it_off(self):
        class Video(FakeSession):
            video = []

            async def send_realtime_input(self, audio=None, video=None, **kw):
                if video is not None:
                    self.video.append(video)
                elif audio is not None:
                    self.sent_audio.append(audio)

        session = Video([[msg(server_content=content(input_transcription=said("see what I see"))),
                          tool_call(fc("camera_watch", {"on": True}, "1")), 0.6,
                          msg(server_content=content(turn_complete=True))]])

        def turn_on():
            features.set_on("camera", True)
            camera._status(gesture="")
            return res.ok("The camera is on.", "a picture arrived")
        made = []

        def factory(send, notify):
            made.append(camsight.CamSight(send, notify=notify, frame=lambda: STILL, title=lambda: "Notepad", say=lambda *_: None))
            return made[0]
        s, _ = make(session, tools=[camera_tool.camera_watch])
        s.camera_factory = factory
        with mock.patch.object(camera, "turn_on", turn_on), mock.patch.object(config, "FOLLOWUP_SECONDS", 0.2), \
                mock.patch.object(config, "CAMERA_SIGHT_SILENCE", 0.8), mock.patch.object(config, "GEMINI_API_KEY", "fake"):
            s.converse(None, say=lambda *_: None)
        self.assertTrue(session.video)
        self.assertEqual(session.video[0].mime_type, "image/jpeg")
        self.assertFalse(made[0].watching)  # silence closed the line
        self.assertIsNone(camsight.current())
        self.assertFalse(features.on("camera"))

    def test_silence_keeps_the_line_open_longer_only_while_watching(self):
        convo = live._Convo(lambda: 0.0)
        s, _ = make(FakeSession([]))
        usual = s._window(convo)
        convo.camera = pytypes.SimpleNamespace(watching=True, by_itself=False)
        self.assertEqual(s._window(convo), max(usual, config.CAMERA_SIGHT_SILENCE))


if __name__ == "__main__":
    unittest.main()
