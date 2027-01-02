"""The HUD's feed, the privacy page's delete buttons and the camera that stays off until asked."""
import time
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import appdata, appwindow, camera, captions, config, confirm, features, hud, memory, privacy, request, status
from jarvis import result as res
from jarvis.tools import camera_tool
from jarvis.tools.camera_tool import camera_look


def clean():
    for name in ("hud.json", "features.json", "app.json", "camera.on", "camera.json", "camera.jpg", "why.jsonl", "rules.json"):
        (config.DATA_DIR / name).unlink(missing_ok=True)


class Base(unittest.TestCase):
    def setUp(self):
        clean()
        self.addCleanup(clean)
        hud.delete()


class Feed(Base):
    def test_words_answer_and_a_new_question(self):
        screen = captions.Captions(enabled=lambda: False)  # subtitles off: the HUD still gets the words
        screen.heard("what is the capital of Lesotho")
        screen.reply_begin()
        screen.reply_sentence("Maseru.")
        screen.reply_sentence("It is in the west.")
        hud.flush()
        found = hud.read()
        self.assertEqual((found["heard"], found["answer"]), ("what is the capital of Lesotho", "Maseru. It is in the west."))
        screen.live_heard("and of Botswana")
        hud.flush()
        self.assertEqual(hud.read()["answer"], "")

    def test_a_running_tool_shows_as_acting_and_hides_typed_text(self):
        step = hud.step_start("pc_type", request.safe_args({"text": "my password"}))
        hud.flush()
        with mock.patch.object(status, "read", lambda *a, **k: "thinking"):
            self.assertEqual(hud.read()["state"], "acting")
            self.assertNotIn("password", hud.read()["steps"][0]["text"])
            self.assertEqual(hud.read(time.time() + hud.STALE + 1)["state"], "thinking")
            hud.step_end(step, True)
            hud.flush()
            self.assertEqual(hud.read()["state"], "thinking")

    def test_the_app_reads_it_and_the_page_is_one_offline_file(self):
        api = appwindow.Api()
        self.assertEqual(api.hud()["camera"]["on"], False)
        self.assertFalse(api.hud()["earth"])
        api.set_earth(True)
        self.assertTrue(api.hud()["earth"])
        html = appwindow.page()
        for marker in ("/*HUD*/", "/*HUDCSS*/", "/*EARTH*/", "/*THREE*/", "<script src="):
            self.assertNotIn(marker, html)
        # the Earth pictures are handed over on request (they would make the page too big to load), still from this PC only
        self.assertIn("data:image/jpeg;base64,", api.earth_maps()["brc"])


class Privacy(Base):
    def test_taught_jobs_wake_recordings_and_research_are_listed_and_deletable(self):
        from jarvis import jobs, selfcheck, wakemodel, watchme, words
        kept = [watchme._file(), words.path(), selfcheck.file(), wakemodel.train_dir() / "positive" / "1.wav",
                wakemodel.model_dir() / "hey_jarvis.onnx", jobs._folder() / "report.md", config.DATA_DIR / "jobs.json"]
        for path in kept:
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text("x", encoding="utf-8")
        covered = [p for s in privacy.stores() for p in privacy._found(s[3])]
        for path in kept:
            self.assertTrue(any(path == c or c in path.parents for c in covered), path.name)
        self.addCleanup(lambda: [path.unlink(missing_ok=True) for path in kept])  # other tests read these files
        for key in ("wake", "research"):
            self.assertEqual(privacy.delete(key), "Deleted.")
        self.assertFalse(wakemodel.train_dir().exists() or wakemodel.model_dir().exists() or jobs._folder().exists())

    def test_one_kind_is_deleted_with_its_backup_and_the_rest_stays(self):
        day = config.DATA_DIR / "backup" / "2026-01-01"
        day.mkdir(parents=True, exist_ok=True)
        for place in (config.DATA_DIR, day):
            (place / "rules.json").write_text("[]", encoding="utf-8")
        (config.DATA_DIR / "why.jsonl").write_text("{}\n", encoding="utf-8")
        self.assertEqual(privacy.delete("skills"), "Deleted.")
        self.assertFalse((config.DATA_DIR / "rules.json").exists() or (day / "rules.json").exists())
        self.assertTrue((config.DATA_DIR / "why.jsonl").exists())
        self.assertIn("no such", privacy.delete(".env"))

    def test_memory_rows_go(self):
        with memory.db():
            memory.db().execute("INSERT OR REPLACE INTO facts (key, value, updated) VALUES ('colour', 'blue', 'now')")
        privacy.delete("memory")
        self.assertEqual(memory.all_facts(), [])
        self.assertTrue(next(s for s in privacy.listing() if s["key"] == "memory")["empty"])


class Camera(Base):
    def setUp(self):
        super().setUp()
        camera._said.clear()

    def test_off_until_you_turn_it_on_and_off_again_after_a_restart(self):
        self.assertFalse(features.on("camera"))
        with mock.patch.object(camera, "installed", lambda: True):
            self.assertIn("off", str(camera_look("where are my keys")))
        features.set_on("camera", True)
        camera.off_at_start()
        self.assertFalse(features.on("camera"))

    def test_one_look_while_on(self):
        (config.DATA_DIR / "camera.on").write_text("on")
        camera._status(gesture="")
        camera.picture_file().write_bytes(b"jpg")
        with mock.patch.object(camera_tool, "_ask", lambda jpg, q: "It says milk."), mock.patch.object(camera, "installed", lambda: True):
            self.assertEqual(str(camera_look("read this")), "It says milk.")
        camera.shutdown()
        self.assertFalse(camera.picture_file().exists())

    def test_missing_parts_never_say_on_and_ask_with_new_words_each_time(self):
        asked = []
        with mock.patch.object(camera, "installed", lambda: False), \
                mock.patch.object(confirm, "permission", lambda q: asked.append(q) or res.refused("no", "user_no")):
            said = [features.try_local("turn on camera").say for _ in range(3)]
        self.assertEqual(len(set(asked)), 3)
        self.assertIn("200 MB", asked[0])
        self.assertFalse(features.on("camera"))
        self.assertFalse(any("camera is on" in line.lower() for line in said))
        self.assertNotEqual(said[0], said[1])

    def test_another_app_holding_the_webcam_is_named(self):
        with mock.patch.object(camera, "installed", lambda: True), mock.patch.object(camera, "holder", lambda: "the Camera app"), \
                mock.patch.object(confirm, "permission", lambda q: res.refused("no", "user_no", "You said no, so I changed nothing.")):
            first = features.try_local("turn on camera")
            second = camera_look("what am I holding")
        self.assertEqual(first.say, "Close the Camera app, it is holding the webcam.")
        self.assertNotEqual(second.say, first.say)
        self.assertFalse(features.on("camera"))
        self.assertEqual(camera.app_name("Microsoft.WindowsCamera_8wekyb3d8bbwe"), "the Camera app")
        self.assertEqual(camera.app_name("C:#Program Files#Zoom#bin#Zoom.exe"), "Zoom")

    def test_a_hand_sign_counts_once_when_held_and_scroll_repeats(self):
        hands = camera.Gestures()
        seen = [hands.seen("Open_Palm", t / 10) for t in range(0, 30)]
        self.assertEqual([a for a in seen if a], ["stop"])
        seen = [hands.seen("Pointing_Up", 10 + t / 10) for t in range(0, 22)]
        self.assertGreater(seen.count("up"), 1)
        self.assertEqual(hands.seen("None", 20), "")

    def test_fans_and_privacy_can_be_asked_for(self):
        with mock.patch.object(appwindow, "launch", lambda: True):
            from jarvis import localcmd
            localcmd.try_local("show the privacy page")
        self.assertIn("privacy", appdata.visible())


if __name__ == "__main__":
    unittest.main()
