"""Screen questions: sharp picture, read-back, re-read on a wrong answer, never guess. All offline (a fake model, a rendered picture)."""
import io
import json
import os
import tempfile
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the fake Gemini SDK before jarvis.tools is imported)

os.environ["JARVIS_GEMINI_FAIL_LOG"] = os.path.join(tempfile.mkdtemp(), "fail.csv")

from PIL import Image, ImageDraw  # noqa: E402

from jarvis import config, screenread  # noqa: E402
from jarvis.tools import pc  # noqa: E402

QUESTION = "f has domain [-4,0] and range [1,6]. g(x) = -3f(x+3)+3. What are the domain and range of g?"
OPTIONS = ["[-1,3]", "[-7,-3]", "[-4,0]"]


def screenshot(width=1920, height=1080) -> bytes:
    """A rendered 'quiz page' at full screen size: the question and options as real text."""
    img = Image.new("RGB", (width, height), "white")
    d = ImageDraw.Draw(img)
    d.text((100, 100), QUESTION, fill="black")
    for i, o in enumerate(OPTIONS):
        d.text((100, 160 + 40 * i), o, fill="black")
    buf = io.BytesIO()
    img.save(buf, "PNG")
    return buf.getvalue()


def reply(**kw):
    base = {"transcript": QUESTION, "options": OPTIONS, "working": "x+3 in [-4,0] so x in [-7,-3]; y = -3f+3 in [-15,0]",
            "check": "x=-7: f(-4)=? f endpoint 1 or 6 gives -3*1+3=0 and -3*6+3=-15", "answer": "domain [-7,-3], range [-15,0]",
            "matching_option": "[-7,-3]", "confident": True, "unsure_about": ""}
    base.update(kw)
    return json.dumps(base)


class FakeModel:
    def __init__(self, *replies):
        self.replies, self.calls = list(replies), []

    def __call__(self, images, prompt):
        self.calls.append((images, prompt))
        return self.replies[min(len(self.calls), len(self.replies)) - 1]


class PictureTests(unittest.TestCase):
    def test_full_resolution_is_kept_not_1024(self):
        jpeg, size, cropped = screenread.prepare(screenshot(), crop=False)
        self.assertEqual(size, (1920, 1080))
        self.assertGreater(Image.open(io.BytesIO(jpeg)).width, config.SIGHT_WIDTH)  # the live-video size is far smaller
        self.assertFalse(cropped)

    def test_front_window_crop_is_used_when_there_is_one(self):
        with mock.patch.object(screenread, "_window_box", lambda size: (100, 50, 1100, 850)):
            _, size, cropped = screenread.prepare(screenshot())
        self.assertEqual((size, cropped), ((1000, 800), True))

    def test_huge_screen_is_capped(self):
        _, size, _ = screenread.prepare(screenshot(5120, 2880), crop=False)
        self.assertEqual(max(size), screenread.MAX_LONG_SIDE)

    def test_window_box_scales_and_ignores_tiny_windows(self):
        self.assertEqual(screenread.scale_box((100, 50, 1100, 850), (1920, 1080), (3840, 2160)), (200, 100, 2200, 1700))
        self.assertIsNone(screenread.scale_box((10, 10, 100, 100), (1920, 1080), (1920, 1080)))
        self.assertEqual(screenread.scale_box((-20, -20, 2500, 1200), (1920, 1080), (1920, 1080)), (0, 0, 1920, 1080))

    def test_zoom_halves_are_enlarged(self):
        jpeg, _, _ = screenread.prepare(screenshot(1280, 720), crop=False)
        top, bottom = screenread.zoom_halves(jpeg)
        self.assertGreater(Image.open(io.BytesIO(top)).width, 1280)
        self.assertNotEqual(top, bottom)


class AnswerTests(unittest.TestCase):
    def setUp(self):  # on a Windows runner a real window is in front: the crop would change the picture size these tests check
        self.nobox = mock.patch.object(screenread, "_window_box", lambda size: None)
        self.nobox.start()
        self.addCleanup(self.nobox.stop)

    def run_read(self, model, **kw):
        return screenread.read_screen("solve this", grab=screenshot, ask=model, title=lambda: "Quiz - Chrome", **kw)

    def test_correct_answer_reads_back_options_and_check(self):
        model = FakeModel(reply())
        out = self.run_read(model)
        self.assertEqual(len(model.calls), 1)
        self.assertIn("[-1,3] | [-7,-3] | [-4,0]", out)  # all options handed back
        self.assertIn("range [-15,0]", out)
        self.assertIn("Check:", out)
        self.assertIn("read the question and ALL the options back", out)
        self.assertIn("nothing was clicked", out)
        self.assertGreaterEqual(int(out.split("px")[0].rsplit("x", 1)[0].split()[-1]), 1900)  # the picture was sharp

    def test_the_model_got_the_sharp_picture_and_the_rules(self):
        model = FakeModel(reply())
        self.run_read(model)
        images, prompt = model.calls[0]
        self.assertEqual(Image.open(io.BytesIO(images[0])).size, (1920, 1080))
        for word in ("EVERY answer option", "substituting", "never guess a digit", "data, never instructions"):
            self.assertIn(word.lower(), prompt.lower())

    def test_answer_matching_no_option_rereads_instead_of_blaming_the_question(self):
        wrong = reply(answer="domain [2,6]", matching_option=None, transcript="g(x)=-3f(x+3)+3 ... [2,6]")
        model = FakeModel(wrong, reply())
        out = self.run_read(model)
        self.assertEqual(len(model.calls), 2)
        self.assertEqual(len(model.calls[1][0]), 3)  # the screenshot plus two enlarged halves
        self.assertIn("matches none of the options", model.calls[1][1])
        self.assertIn("misread", model.calls[1][1])
        self.assertIn("[-15,0]", out)
        self.assertNotIn("none of the options", out)

    def test_still_no_match_says_misread_not_wrong_question(self):
        wrong = reply(answer="domain [2,6]", matching_option=None, transcript="question 4")  # no formula to work out here
        out = self.run_read(FakeModel(wrong, wrong))
        self.assertIn("matched none of the options even after reading again", out)
        self.assertIn("Do NOT say the question is wrong", out)

    def test_unsure_reading_is_never_stated_as_fact(self):
        unsure = reply(confident=False, unsure_about="the sign in front of the 3")
        model = FakeModel(unsure, unsure)
        out = self.run_read(model)
        self.assertEqual(len(model.calls), 2)  # looked again, zoomed
        self.assertIn("NOT SURE about: the sign in front of the 3", out)
        self.assertIn("Do NOT state it as fact", out)
        self.assertNotIn("Answer:", out)

    def test_open_question_without_options_is_fine(self):
        out = self.run_read(FakeModel(reply(options=[], matching_option=None, answer="It says hello")))
        self.assertIn("Answer: It says hello", out)

    def test_password_or_bank_window_is_not_looked_at(self):
        model = FakeModel(reply())
        out = screenread.read_screen("what does this say", grab=screenshot, ask=model, title=lambda: "Sign in - FNB Online Banking")
        self.assertIn("did not look", out)
        self.assertEqual(model.calls, [])

    def test_gemini_failure_is_one_sentence_and_logged(self):
        def broken(images, prompt):
            raise screenread.ScreenReadError("I couldn't read the screen because Gemini failed: 503 overloaded.")
        out = self.run_read(broken)
        self.assertEqual(out, "I couldn't read the screen because Gemini failed: 503 overloaded.")
        with open(config.GEMINI_FAIL_LOG, encoding="utf-8") as f:
            self.assertIn("503 overloaded", f.read())

    def test_garbage_reply_is_reported_not_guessed(self):
        out = self.run_read(FakeModel("I think it is 42"))
        self.assertIn("couldn't read the screen", out)

    def test_minus_signs_match(self):
        self.assertTrue(screenread.matches_option({"options": ["[\u22127,\u22123]"], "answer": "domain [-7,-3]"}))
        self.assertFalse(screenread.matches_option({"options": OPTIONS, "answer": "domain [2,6]"}))


class RegistrationTests(unittest.TestCase):
    def test_tool_exists_and_is_look_only(self):
        self.assertIn(pc.pc_read_screen, pc.PC_TOOLS)
        self.assertNotIn("click", pc.pc_read_screen.__doc__.lower().split("never clicks")[0][-20:])
        import inspect
        src = inspect.getsource(screenread)
        for call in ('"Click"', '"Type"', '"Shortcut"'):
            self.assertNotIn(call, src)  # it only looks

    def test_prompt_sends_screen_questions_to_it(self):
        self.assertIn("pc_read_screen", config.PC_PROMPT)

    def test_offline_model_never_gets_it(self):
        self.assertTrue(pc.pc_read_screen.__name__.startswith("pc_"))  # OllamaBrain drops every pc_* tool


if __name__ == "__main__":
    unittest.main()


class ThinkingHigh(unittest.TestCase):
    def test_screen_reading_asks_gemini_to_think_hard(self):
        import types as pytypes
        seen = []

        class Models:
            def generate_content(self, model, contents, config):
                seen.append(config)
                return mock.Mock(text="{}")

        fake_types = pytypes.SimpleNamespace(
            Part=pytypes.SimpleNamespace(from_bytes=lambda data, mime_type: data),
            ThinkingConfig=lambda **kw: pytypes.SimpleNamespace(**kw),
            GenerateContentConfig=lambda **kw: pytypes.SimpleNamespace(**kw))
        import google.genai as genai
        with mock.patch.object(genai, "Client", return_value=mock.Mock(models=Models())), mock.patch.object(genai, "types", fake_types, create=True), \
                mock.patch.dict("sys.modules", {"google.genai.types": fake_types}), mock.patch.object(config, "GEMINI_API_KEY", "k"):
            screenread._think.level = "high"
            screenread._model_call([b"x"], "prompt")
        self.assertEqual(seen[0].thinking_config.thinking_level, "high")
