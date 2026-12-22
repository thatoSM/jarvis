"""The one look (jarvis/look.py): what the bar shows, when it hides, and that the eye cannot be hidden."""
import unittest
from unittest import mock

import numpy as np

from jarvis import captions, config, look, status

EMPTY = captions.View([], 0.0)
WORDS = captions.View([[("hello", "heard")]], 1.0)


class FakeWindow:
    def __init__(self, full=False):
        self.full, self.alpha, self.pictures, self.visible = full, 0.0, 0, False

    def scale(self):
        return 1.0

    def screen_width(self):
        return 1920

    def fullscreen(self):
        return self.full

    def animations(self):
        return True

    def picture(self, size, data):
        assert len(data) == size[0] * size[1] * 4
        self.pictures += 1

    def show(self, alpha):
        self.visible, self.alpha = True, alpha

    def hide(self):
        self.visible = False


class LookTests(unittest.TestCase):
    def setUp(self):
        self.t = 100.0
        look.now.__init__(clock=lambda: self.t)
        self.addCleanup(look.now.__init__)

    def bar(self, window):
        bar = look.LookBar(captions.CaptionModel(clock=lambda: self.t), enabled=lambda: True, window=lambda: window, clock=lambda: self.t)
        bar.window, bar.renderer = window, look.Renderer(1.0, 1920)
        return bar

    def step(self, bar, seconds=0.05):
        self.t += seconds
        return bar.tick()

    def test_states_and_priority(self):
        self.assertFalse(look.scene(EMPTY).visible)
        look.now.state = "listening"
        self.assertEqual((look.scene(EMPTY).orb, look.scene(EMPTY).label), ("listening", ""))
        look.now.problem("Gemini is down.")
        self.assertEqual(look.scene(EMPTY).orb, "problem")
        look.now.waiting = True
        self.assertEqual(look.scene(EMPTY).label, "Say yes or no")

    def test_full_screen_hides_everything_but_the_eye(self):
        look.now.state = "speaking"
        self.assertFalse(look.scene(WORDS, fullscreen=True).visible)
        look.now.sight = "on"
        seen = look.scene(EMPTY, fullscreen=True)
        self.assertTrue(seen.visible)
        self.assertEqual(seen.eye, "Can see your screen")

    def test_fades_in_within_150ms_and_out_when_done(self):
        window = FakeWindow()
        bar = self.bar(window)
        self.step(bar)
        look.now.state = "listening"
        for _ in range(3):
            self.step(bar)
        self.assertEqual(window.alpha, 1.0)
        look.now.state = "idle"
        for _ in range(4):
            self.step(bar)
        self.assertFalse(window.visible)

    def test_nothing_is_redrawn_when_nothing_moves(self):
        window = FakeWindow()
        bar = self.bar(window)
        look.now.waiting = True
        for _ in range(20):
            self.step(bar)
        self.assertEqual(window.pictures, 1)

    def test_slim_bar_is_sized_to_its_text_and_capped_at_40_percent(self):
        look.now.state = "speaking"
        renderer = look.Renderer(1.0, 1920)
        short = renderer.frame(look.scene(captions.View([[("Yes.", "reply")]], 1.0)))
        long = renderer.frame(look.scene(captions.View([[("word " * 200, "reply")]], 1.0)))
        self.assertLess(short.width, 200)
        self.assertLessEqual(long.width, 768)
        self.assertLess(long.height, 90, "two lines at most")

    def test_no_words_for_listening_thinking_or_speaking(self):
        renderer = look.Renderer(1.0, 1920)
        for state in ("listening", "thinking", "speaking"):
            look.now.state = state
            seen = look.scene(EMPTY)
            self.assertEqual((seen.label, seen.lines), ("", ()), state)
            self.assertEqual(renderer.frame(seen).width, look.PAD * 2 + look.ORB, "only the orb")
        self.assertNotEqual(look._orb_colour("listening"), look._orb_colour("speaking"))

    def test_reconnecting_and_the_colours(self):
        status.publish("reconnecting")
        self.addCleanup(status.clear)
        self.assertEqual(look.scene(EMPTY).label, "Reconnecting")
        self.assertEqual((look.BACKGROUND, look.BORDER, look.TEXT, look.MINE, look.NORMAL, look.NEEDS_YES, look.PROBLEM),
                         ("#111A24", "#2B3A4A", "#EEF4FA", "#9FB0C0", "#4CC9F0", "#F5B942", "#FF7A70"))

    def test_the_bar_runs_in_its_own_thread_and_falls_back_when_it_cannot_draw(self):
        window = FakeWindow()
        bar = look.LookBar(captions.CaptionModel(), enabled=lambda: True, window=lambda: window, log=lambda *_: None)
        self.assertTrue(bar.start())
        bar.close()

        def broken():
            raise OSError("no window")
        self.assertFalse(look.LookBar(captions.CaptionModel(), window=broken, log=lambda *_: None).start())

    def test_classic_look_opens_no_new_bar(self):
        with mock.patch.object(config, "LOOK", "classic"):
            self.assertIsNone(look.open_bar(captions.CaptionModel()))

    def test_sign_falls_back_to_the_old_one(self):
        old = mock.Mock()
        with mock.patch.object(look, "open_bar", return_value=None), mock.patch.object(look, "_bar", None):
            sign = look.Sign(lambda: old)
            sign.show()
        old.show.assert_called_once()
        self.assertEqual(look.now.sight, "on")

    def test_voice_levels_follow_the_audio(self):
        look.now.voice(np.concatenate([np.zeros(800), np.full(800, 6000)]).astype(np.int16), 16000)
        self.assertEqual(look.now.voice_level(), 0.0)
        self.t += 0.06
        self.assertGreater(look.now.voice_level(), 0.5)

    def test_waiting_covers_the_tray_state_then_gives_it_back(self):
        with mock.patch.object(status, "PATH", status.PATH.with_name("state-test.txt")):
            status.publish("thinking")
            look.waiting(True)
            status.publish("listening")
            self.assertEqual(status.read(), "waiting")
            look.waiting(False)
            self.assertEqual(status.read(), "listening")
            status.clear()


if __name__ == "__main__":
    unittest.main()
