"""Gemini 503 -> retry, then flash-lite, then Ollama. Ollama never fakes a PC action. Tool names are never spoken.
Also: doctor warnings (mic gain, voiceprint, Whisper), autostart log pipe, default hotwords. All offline."""
import contextlib
import io
import os
import subprocess
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "fb.db")
os.environ["GEMINI_API_KEY"] = "fake-key"

from jarvis import autostart, brain as brain_module, config, doctor, speechclean  # noqa: E402
from jarvis.ollama_brain import OllamaBrain  # noqa: E402


class Overloaded(Exception):
    code = 503


def chunk(text):
    parts = [types.SimpleNamespace(text=text)]
    return types.SimpleNamespace(candidates=[types.SimpleNamespace(content=types.SimpleNamespace(parts=parts))])


def gemini(script):
    """A GeminiBrain whose chat plays `script`: one entry per call, an Exception (raised) or a text (answered)."""
    calls, models = [], []

    class Chat:
        def send_message_stream(self, text):
            item = script[len(calls)]
            calls.append(item)
            if isinstance(item, Exception):
                raise item
            return iter([chunk(item)])

    g = brain_module.GeminiBrain.__new__(brain_module.GeminiBrain)
    g.chat, g.sleeps, g.now = Chat(), [], 0.0
    g.sleep = lambda s: g.sleeps.append(s)
    g.clock = lambda: g.now
    g.load_history = lambda: models.append(g.model)
    g.calls, g.reloads = calls, models
    return g


class ServerError(Exception):
    code = 500  # a passing error that is not "busy": still worth another try


class RetryTests(unittest.TestCase):
    def setUp(self):
        self._r, config.GEMINI_RETRIES = config.GEMINI_RETRIES, 2  # the 3-tries behaviour, still available through .env
        self.addCleanup(lambda: setattr(config, "GEMINI_RETRIES", self._r))

    def test_by_default_the_first_503_goes_straight_to_the_lighter_model(self):
        config.GEMINI_RETRIES = 0
        g = gemini([Overloaded("503"), "From lite."])
        self.assertEqual(g.ask("hi", on_sentence=lambda s: None), "From lite.")
        self.assertEqual((g.sleeps, g.model, len(g.calls)), ([], config.GEMINI_FALLBACK_MODEL, 2))

    def test_two_500_then_success_on_the_same_model(self):
        g = gemini([ServerError("500"), ServerError("500"), "Hello there."])
        self.assertEqual(g.ask("hi", on_sentence=lambda s: None), "Hello there.")
        self.assertEqual(g.sleeps, [1, 2])  # backoff
        self.assertEqual(g.model, config.GEMINI_MODEL)

    def test_main_model_down_goes_to_flash_lite_then_stays_there_a_minute(self):
        g = gemini([Overloaded("503"), "From lite.", "Again lite."])
        self.assertEqual(g.ask("hi", on_sentence=lambda s: None), "From lite.")
        self.assertEqual(g.model, config.GEMINI_FALLBACK_MODEL)
        self.assertEqual(g.ask("again", on_sentence=lambda s: None), "Again lite.")  # no retries on the broken model
        self.assertEqual(len(g.calls), 3)

    def test_everything_down_raises_so_brain_can_use_ollama(self):
        g = gemini([Overloaded("503 UNAVAILABLE")] * 2)
        with self.assertRaises(Overloaded):
            g.ask("hi", on_sentence=lambda s: None)
        self.assertEqual(len(g.calls), 2)  # one try on each of the two models, even with retries switched on
        self.assertEqual(g.model, config.GEMINI_MODEL)  # next question starts on the main model again

    def test_a_bad_key_is_not_retried(self):
        g = gemini([ValueError("API key not valid")])
        with self.assertRaises(ValueError):
            g.ask("hi", on_sentence=lambda s: None)
        self.assertEqual(len(g.calls), 1)

    def test_503_after_a_sentence_was_spoken_is_not_retried(self):
        class Chat:
            n = 0

            def send_message_stream(self, text):
                Chat.n += 1

                def gen():
                    yield chunk("First half. ")
                    raise Overloaded("503")
                return gen()
        g = gemini([])
        g.chat = Chat()
        with self.assertRaises(Overloaded):
            g.ask("hi", on_sentence=lambda s: None)
        self.assertEqual(Chat.n, 1)  # a retry would say the answer twice


def ollama_saying(text):
    with mock.patch.object(OllamaBrain, "load_history", lambda self: setattr(self, "history", [])):
        o = OllamaBrain()
    o._stream = lambda messages: iter([{"message": {"content": text}}])
    return o


class OllamaHonestyTests(unittest.TestCase):
    def test_ollama_has_no_pc_tools(self):
        o = ollama_saying("")
        self.assertFalse([n for n in o.tools if n.startswith("pc_")])
        self.assertFalse([s for s in o.schemas if s["function"]["name"].startswith("pc_")])

    def test_made_up_screen_report_is_replaced_and_never_spoken(self):
        o = ollama_saying("pc_look\nThe YouTube channel is now visible.")
        spoken = []
        answer = o.ask("look at my screen", on_sentence=spoken.append)
        self.assertEqual(answer, config.PC_NEEDS_INTERNET)
        self.assertEqual(spoken, [config.PC_NEEDS_INTERNET])

    def test_local_prompt_tells_it_pc_control_needs_internet(self):
        self.assertIn(config.PC_NEEDS_INTERNET, config.system_prompt(local=True))

    def test_full_chain_503_to_ollama(self):
        g = gemini([Overloaded("503")] * 6)
        o = ollama_saying("pc_look\nThe page is now visible.")
        b = object.__new__(brain_module.Brain)
        b.backends, b.active, b._down, b.clock = [g, o], "gemini", {}, time.monotonic
        b.notice, b.probe, b.timings = (lambda *_a: None), None, {}
        spoken = []
        with mock.patch.object(brain_module.memory, "save_message"):
            answer = b.ask("look at my screen", on_sentence=spoken.append)
        self.assertEqual(answer, config.PC_NEEDS_INTERNET)
        self.assertEqual(spoken, ["Gemini isn't working because Google's servers are overloaded, so I'm using my offline brain.",
                                  config.PC_NEEDS_INTERNET])  # ONE sentence why, then the honest refusal


class SpeechCleanTests(unittest.TestCase):
    def test_tool_names_are_removed(self):
        self.assertEqual(speechclean.scrub("pc_look\nI opened it."), "I opened it.")
        self.assertFalse(speechclean.mentions_tool(speechclean.scrub("Used open_app and get_time.")))
        self.assertEqual(speechclean.scrub("Nothing special here."), "Nothing special here.")

    def test_normal_words_with_underscores_elsewhere_are_kept(self):
        self.assertFalse(speechclean.mentions_tool("my_own_variable is fine"))

    def test_brain_scrubs_spoken_sentences(self):
        g = gemini(["Calling pc_click now. Done."])
        b = object.__new__(brain_module.Brain)
        b.backends, b.active, b._down, b.clock = [g], "gemini", {}, time.monotonic
        b.notice, b.probe, b.timings = (lambda *_a: None), None, {}
        spoken = []
        with mock.patch.object(brain_module.memory, "save_message"):
            b.ask("hi", on_sentence=spoken.append)
        self.assertFalse([s for s in spoken if "pc_" in s])


class DoctorTests(unittest.TestCase):
    def test_quiet_mic_warns_at_12x_and_not_below(self):
        for gain, expect in ((14.0, ["WARN"]), (12.0, ["WARN"]), (6.0, [])):
            path = Path(tempfile.mkdtemp()) / "w.csv"
            path.write_text("time,how,score,threshold,frames,gain,heard\n" + "".join(f"t,model,0.9,0.5,2,{gain},\n" for _ in range(5)))
            with mock.patch("jarvis.wakelog.PATH", path), contextlib.redirect_stdout(io.StringIO()):
                self.assertEqual([lvl for lvl, _, _ in doctor._mic_gain()], expect, gain)

    def test_no_voiceprint_warns_even_if_the_model_cannot_load(self):
        gone = Path(tempfile.mkdtemp()) / "voiceprint.npz"
        with mock.patch.object(config, "SPEAKER_VERIFY", True), mock.patch.object(config, "SPEAKER_PRINT", gone), \
                mock.patch("jarvis.speakerid.Embedder", side_effect=RuntimeError("no model")):
            found = list(doctor._speaker())
        self.assertTrue(any("voiceprint.npz" in what and level == "WARN" for level, what, _ in found))

    def test_doctor_shows_what_whisper_really_loaded(self):
        path = Path(tempfile.mkdtemp()) / "w.txt"
        path.write_text("CPU fallback|small.en on the CPU because: Only 900 MB of VRAM free|2026-12-20 20:18:00\n")
        out = io.StringIO()
        with mock.patch.object(config, "WHISPER_STATUS_FILE", path), mock.patch.object(config, "WHISPER_DEVICE", "auto"), \
                mock.patch("jarvis.packs.wants_offline", return_value=True), contextlib.redirect_stdout(out):
            found = list(doctor._whisper_loaded())
        self.assertIn("small.en on the CPU because: Only 900 MB", out.getvalue())
        self.assertEqual([lvl for lvl, _, _ in found], ["WARN"])


class ConfigTests(unittest.TestCase):
    def test_default_hotwords(self):
        for word in ("YouTube", "Chrome", "Google", "Jarvis"):
            self.assertIn(word, config.WHISPER_HOTWORDS)


class AutostartPipeTests(unittest.TestCase):
    def test_child_output_reaches_the_log_even_after_a_rotation(self):
        tmp = Path(tempfile.mkdtemp())
        log_path = tmp / "autostart.log"
        autostart.setup_logging(log_path, capture_prints=False)
        child = subprocess.Popen([sys.executable, "-c", "print('hello from the child', flush=True)"],
                                 stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
        autostart.Supervisor._pump(child)
        child.wait(timeout=20)
        deadline = time.time() + 5
        while time.time() < deadline and "hello from the child" not in log_path.read_text():
            time.sleep(0.05)
        autostart.log.handlers[0].doRollover()  # what happens at 512 KB: the same single writer keeps going
        autostart.log.info("after rotation")
        self.assertIn("hello from the child", (tmp / "autostart.log.1").read_text())
        self.assertIn("after rotation", log_path.read_text())


if __name__ == "__main__":
    unittest.main()
