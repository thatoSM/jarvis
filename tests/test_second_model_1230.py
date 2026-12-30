"""30 December: the strong picture model has 20 free requests a day. When it is refused for quota, another strong one with its own
limit reads the picture; nothing else about the order changes."""
import unittest
from unittest import mock

from jarvis import config, screenread
from jarvis.tools import camera_tool

MAIN, SECOND, LIGHT = config.GEMINI_MODEL, "gemini-3.8-flash", config.GEMINI_FALLBACK_MODEL


class Refused(Exception):
    def __init__(self, code, text=""):
        super().__init__(f"{code} {text}")
        self.code = code


class Order(unittest.TestCase):
    def setUp(self):
        screenread._out_until.clear()
        self.addCleanup(screenread._out_until.clear)
        on = mock.patch.object(config, "GEMINI_SECOND_MODEL", SECOND)
        on.start()
        self.addCleanup(on.stop)
        self.asked = []

    def look(self, **errors):
        def call(model):
            self.asked.append(model)
            if err := errors.get({MAIN: "main", SECOND: "second", LIGHT: "light"}[model]):
                raise err
            return model
        return screenread.first_answer(call, screenread.picture_models(), 8.0)

    def test_429_goes_to_the_second_and_is_remembered(self):
        self.assertEqual(self.look(main=Refused(429, "RESOURCE_EXHAUSTED GenerateRequestsPerDay")), SECOND)
        self.asked.clear()
        self.assertEqual(self.look(), SECOND)
        self.assertEqual(self.asked, [SECOND])

    def test_429_then_503_goes_to_the_light_one(self):
        self.assertEqual(self.look(main=Refused(429), second=Refused(503)), LIGHT)
        self.assertEqual(self.asked, [MAIN, SECOND, LIGHT])

    def test_without_429_the_order_is_as_before(self):
        self.assertEqual(self.look(), MAIN)
        self.asked.clear()
        self.assertEqual(self.look(main=Refused(503)), LIGHT)
        self.assertEqual(self.asked, [MAIN, LIGHT])

    def test_a_slow_second_one_is_not_waited_for_alone(self):
        screenread._note_quota(MAIN, Refused(429))
        import time

        def call(model):
            if model == SECOND:
                time.sleep(1.0)
            return model
        with mock.patch.object(screenread, "SECOND_PATIENCE", 0.1):
            self.assertEqual(screenread.first_answer(call, screenread.picture_models(), 8.0), LIGHT)

    def test_it_is_off_unless_you_set_it(self):
        with mock.patch.object(config, "GEMINI_SECOND_MODEL", ""):
            self.assertEqual(screenread.picture_models(), [MAIN, LIGHT])

    def test_an_ordinary_look_leaves_the_second_one_alone(self):
        screenread._note_quota(MAIN, Refused(429))
        self.assertEqual(screenread.picture_models(strong=False), [MAIN, LIGHT])
        self.assertEqual(screenread.first_answer(lambda m: m, screenread.picture_models(strong=False), 8.0), LIGHT)

    def test_the_camera_skips_a_model_that_is_out(self):
        screenread._note_quota(MAIN, Refused(429))
        with mock.patch.object(camera_tool, "_ask", lambda jpeg, question, model="": model):
            self.assertEqual(camera_tool._ask_either(b"", "what is this"), LIGHT)

    def test_a_per_minute_refusal_is_short(self):
        screenread._note_quota(MAIN, Refused(429, "GenerateRequestsPerMinutePerProject"))
        import time
        self.assertLess(screenread._out_until[MAIN] - time.time(), 70)


if __name__ == "__main__":
    unittest.main()
