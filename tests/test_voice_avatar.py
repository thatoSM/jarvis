"""(Named to sort after test_commands: importing jarvis.config earlier breaks its env setup.)
Avatar maths, file finding (download mocked) and the local server. No window, GPU or internet needed."""
import json
import math
import subprocess
import tempfile
import unittest
import urllib.error
import urllib.request
from unittest import mock
from pathlib import Path

from jarvis import avatar

ROOT = Path(__file__).resolve().parent.parent
GLB = b"glTF" + b"\x00" * 20


class Maths(unittest.TestCase):
    def test_silence_and_gate(self):
        self.assertEqual(avatar.opening_from_rms(0.0), 0.0)
        self.assertEqual(avatar.opening_from_rms(0.005), 0.0)  # below the noise gate

    def test_loud_caps_at_one_and_is_monotonic(self):
        self.assertEqual(avatar.opening_from_rms(1.0), 1.0)
        self.assertLess(avatar.opening_from_rms(0.02), avatar.opening_from_rms(0.05))

    def test_rms_of_fake_audio(self):
        self.assertEqual(avatar.rms_int16([]), 0.0)
        self.assertEqual(avatar.rms_int16([0] * 100), 0.0)
        wave = [int(16384 * math.sin(i / 5)) for i in range(4000)]  # half-scale sine: rms = 0.5/sqrt(2)
        self.assertAlmostEqual(avatar.rms_int16(wave), 0.3536, places=2)

    def test_mouth_opens_faster_than_it_closes(self):
        up = avatar.smooth_mouth(0.0, 1.0, 0.04)
        down = 1.0 - avatar.smooth_mouth(1.0, 0.0, 0.04)
        self.assertGreater(up, down)

    def test_blink_shape(self):
        self.assertEqual(avatar.blink_value(1.0), 0.0)  # between blinks
        self.assertAlmostEqual(avatar.blink_value(0.08), 1.0, places=3)  # middle of a blink
        self.assertAlmostEqual(avatar.blink_value(4.08), 1.0, places=3)  # repeats every 4 s

    def test_face_follows_level_and_survives_errors(self):
        t = [0.0]
        level = [0.2]
        face = avatar.Face(lambda: level[0], clock=lambda: t[0])
        for _ in range(10):
            t[0] += 0.033
            s = face.state()
        self.assertGreater(s["mouth"], 0.9)
        level[0] = 0.0
        for _ in range(60):
            t[0] += 0.033
            s = face.state()
        self.assertLess(s["mouth"], 0.01)
        face.level_fn = lambda: 1 / 0
        t[0] += 0.033
        self.assertIn("mouth", face.state())  # a broken probe must not raise


class FindGlb(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.logs = []
        self.kw = dict(sibling=self.tmp / "no" / "guide.glb", cache=self.tmp / "cache" / "guide.glb", log=self.logs.append)

    def test_env_override_wins(self):
        f = self.tmp / "mine.glb"
        f.write_bytes(GLB)
        self.assertEqual(avatar.find_glb(env={"JARVIS_AVATAR_PATH": str(f)}, **self.kw), f)

    def test_bad_env_path_falls_back_and_says_so(self):
        self.assertIsNone(avatar.find_glb(env={"JARVIS_AVATAR_PATH": "nope.glb"}, **self.kw))
        self.assertIn("built-in", self.logs[0])

    def test_sibling_hololab_then_cache(self):
        s = self.tmp / "hololab.glb"
        s.write_bytes(GLB)
        self.assertEqual(avatar.find_glb(env={}, **dict(self.kw, sibling=s)), s)
        (self.tmp / "cache").mkdir()
        (self.tmp / "cache" / "guide.glb").write_bytes(GLB)
        self.assertEqual(avatar.find_glb(env={}, **self.kw), self.tmp / "cache" / "guide.glb")

    def test_no_model_anywhere_means_built_in_head_and_no_network(self):
        with mock.patch("urllib.request.urlopen", side_effect=AssertionError("must not download")):
            self.assertIsNone(avatar.find_glb(env={}, **self.kw))
        self.assertEqual(self.logs, [])  # nothing to complain about: the built-in head is a normal choice
        self.assertEqual(avatar.choose_model(None), "builtin")
        self.assertEqual(avatar.choose_model(Path("guide.glb")), "glb")


class FakeSpeaker:
    def playback_rms(self):
        return 0.1


class Server(unittest.TestCase):
    def test_start_serves_page_state_and_glb_only(self):
        tmp = Path(tempfile.mkdtemp())
        f = tmp / "g.glb"
        f.write_bytes(GLB)
        opened, logs = [], []
        av = avatar.start(FakeSpeaker(), env={"JARVIS_AVATAR_PATH": str(f)}, open_browser=lambda u: opened.append(u) or True, log=logs.append)
        self.addCleanup(av.close)
        self.assertEqual(opened, [av.url])
        get = lambda p: urllib.request.urlopen(av.url.rstrip("/") + p, timeout=5)
        self.assertIn(b"three", get("/").read())
        self.assertGreater(json.loads(get("/state").read())["mouth"], 0)
        self.assertEqual(get("/guide.glb").read(), GLB)
        self.assertTrue(get("/vendor/three.module.js").read())
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            get("/../avatar.py")
        self.assertEqual(ctx.exception.code, 404)
        req = urllib.request.Request(av.url + "state", headers={"Host": "evil.example"})
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            urllib.request.urlopen(req, timeout=5)
        self.assertEqual(ctx.exception.code, 403)

    def test_without_glb_the_server_says_builtin(self):
        logs = []
        with mock.patch.object(avatar, "SIBLING_PATH", Path("/no/such/guide.glb")), \
                mock.patch.object(avatar, "CACHE_PATH", Path("/no/such/cache.glb")):
            av = avatar.start(FakeSpeaker(), env={}, open_browser=lambda u: True, log=logs.append)
        self.addCleanup(av.close)
        get = lambda p: urllib.request.urlopen(av.url.rstrip("/") + p, timeout=5)
        self.assertEqual(json.loads(get("/info").read()), {"model": "builtin"})
        self.assertIn("built-in", logs[0])
        with self.assertRaises(urllib.error.HTTPError) as ctx:
            get("/guide.glb")
        self.assertEqual(ctx.exception.code, 404)
        self.assertGreater(json.loads(get("/state").read())["mouth"], 0)  # lip sync still works

    def test_with_glb_the_server_says_glb(self):
        f = Path(tempfile.mkdtemp()) / "g.glb"
        f.write_bytes(GLB)
        av = avatar.start(FakeSpeaker(), env={"JARVIS_AVATAR_PATH": str(f)}, open_browser=lambda u: True, log=lambda m: None)
        self.addCleanup(av.close)
        self.assertEqual(json.loads(urllib.request.urlopen(av.url + "info", timeout=5).read()), {"model": "glb"})

    def test_failures_return_none_not_raise(self):
        logs = []
        self.assertIsNone(avatar.start(None, log=logs.append))  # --mute
        self.assertEqual(len(logs), 1)

    def test_no_browser_still_gives_url(self):
        f = Path(tempfile.mkdtemp()) / "g.glb"
        f.write_bytes(GLB)
        logs = []
        av = avatar.start(FakeSpeaker(), env={"JARVIS_AVATAR_PATH": str(f)}, open_browser=lambda u: False, log=logs.append)
        self.addCleanup(av.close)
        self.assertIn(av.url, logs[0])


class NoAssetsCommitted(unittest.TestCase):
    def test_no_model_or_face_image_is_tracked(self):
        try:
            files = subprocess.run(["git", "ls-files"], cwd=ROOT, capture_output=True, text=True, check=True).stdout.split("\n")
        except (OSError, subprocess.CalledProcessError):
            self.skipTest("not a git checkout")
        # docs/look/ holds drawings of the status bar made by jarvis/look.py, not photos
        # the HUD globe's four pictures (public NASA and OpenStreetMap data, see THIRD_PARTY.md): allowed by their exact names only
        globe = {f"jarvis/app/earth/{n}" for n in ("day_2k.webp", "night_2k.webp", "brc_2k.jpg", "wat_2k.webp")}
        bad = [f for f in files if f.lower().endswith((".glb", ".gltf", ".png", ".jpg", ".jpeg", ".webp")) and not f.startswith("docs/look/")
               and f not in globe]
        self.assertEqual(bad, [], "the avatar is a real face: never commit models or photos")


if __name__ == "__main__":
    unittest.main()
