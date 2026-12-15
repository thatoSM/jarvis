"""The selftest's own logic with fake parts (no mic, no speakers). The real walk-through needs your PC.
(Named to sort after test_commands, which swaps in a fake Gemini library before jarvis.brain loads.)"""
import contextlib
import io
import os
import pathlib
import sys
import tempfile
import types
import unittest
from unittest import mock

import numpy as np

os.environ.setdefault("JARVIS_DB", os.path.join(tempfile.mkdtemp(), "selftest-tests.db"))
os.environ["GEMINI_API_KEY"] = "fake-key"
for name in ("sounddevice", "piper_tts"):
    try:
        __import__(name)
    except Exception:
        sys.modules[name] = types.ModuleType(name)

from jarvis import config, latency, memory, selftest  # noqa: E402


class FakeListener:
    def __init__(self, wakes=(True, True, True), heard_text="yes"):
        self.wakes, self.last_score, self.heard_text = list(wakes), 0.9, heard_text

    def wait_for_wake_word(self, timeout=None):
        return self.wakes.pop(0)

    def record_request(self, prefix=(), backchannel=None, no_speech_timeout=None):
        return np.ones(1600, dtype=np.float32) if self.heard_text else np.zeros(0, dtype=np.float32)


class FakeStt:
    def __init__(self, text="yes"):
        self.text = text

    def transcribe(self, audio):
        return self.text


class SelfTestLogicTests(unittest.TestCase):
    def make(self, listener=None, stt=None, keys=()):
        report = selftest.Report(pathlib.Path(tempfile.mkdtemp()) / "x.log", echo=lambda t: None)
        self.addCleanup(report.close)
        keys = list(keys)
        test = selftest.SelfTest(report, None, listener or FakeListener(), stt or FakeStt(), barge=None,
                                 ask_key=lambda prompt: keys.pop(0), sleep=lambda s: None)
        return test, report

    def test_report_is_written_as_it_goes_and_counts_results(self):
        report = selftest.Report(pathlib.Path(tempfile.mkdtemp()) / "a" / "x.log", echo=lambda t: None)
        report.result("one", selftest.PASS)
        report.result("two", selftest.FAIL, "because")
        report.result("three", selftest.SKIP)
        self.assertEqual(report.summary(), {"PASS": 1, "FAIL": 1, "SKIP": 1})
        text = report.path.read_text()  # readable before close(): a crash still leaves a log
        self.assertIn("RESULT two: FAIL - because", text)
        self.assertIn("SUMMARY: 1 passed, 1 failed, 1 skipped", text)
        report.close()

    def test_wake_first_try_needs_all_three(self):
        test, _ = self.make(FakeListener(wakes=(True, True, True)))
        self.assertEqual(test.wake_first_try()[0], selftest.PASS)
        test, _ = self.make(FakeListener(wakes=(True, False, True)))
        status, detail = test.wake_first_try()
        self.assertEqual(status, selftest.FAIL)
        self.assertIn("2/3", detail)

    def test_yes_no_by_voice_then_by_keyboard(self):
        test, _ = self.make(stt=FakeStt("yes please"))
        self.assertTrue(test.ask_yes_no("Did it work?"))
        test, _ = self.make(stt=FakeStt("no"))
        self.assertFalse(test.ask_yes_no("Did it work?"))
        test, _ = self.make(stt=FakeStt("mumble"), keys=["maybe", "y"])  # unclear voice -> typed; a bad key asks again
        self.assertTrue(test.ask_yes_no("Did it work?"))
        test, _ = self.make(listener=FakeListener(heard_text=""), keys=["n"])  # silence -> typed
        self.assertFalse(test.ask_yes_no("Did it work?"))

    def test_one_crashing_scenario_does_not_stop_the_others(self):
        test, report = self.make()
        with mock.patch.object(test, "wake_first_try", side_effect=RuntimeError("no mic")):
            test.run(only={"wake_first_try", "chime_and_hum_are_not_you"})
        names = {n: (s, d) for n, s, d in report.results}
        self.assertEqual(names["wake_first_try"][0], selftest.FAIL)
        self.assertIn("no mic", names["wake_first_try"][1])
        self.assertEqual(names["chime_and_hum_are_not_you"][0], selftest.SKIP)  # no cues: skipped, not crashed

    def test_main_writes_a_log_prints_its_path_and_does_not_touch_your_real_data(self):
        root = pathlib.Path(tempfile.mkdtemp())
        real_db, real_log = memory.DB_PATH, latency.LOG_PATH

        def build(report):
            return None, FakeListener(wakes=(False, False, False)), FakeStt("no"), None, None
        out = io.StringIO()
        try:
            with mock.patch.object(config, "ROOT", root), contextlib.redirect_stdout(out):
                code = selftest.main(["jarvis", "--selftest"], build=build)
        finally:
            memory.DB_PATH, memory._db, latency.LOG_PATH = real_db, None, real_log
        logs = list((root / "data").glob("selftest-2*.log"))
        self.assertEqual(len(logs), 1)
        text = logs[0].read_text()
        for name in selftest.SelfTest.SCENARIOS:
            self.assertIn(f"RESULT {name}:", text)  # every scenario reported, even when parts are missing
        self.assertIn("settings:", text)
        self.assertIn(str(logs[0]), out.getvalue())  # the path is the last thing printed
        self.assertEqual(code, 1)  # a failed scenario = non-zero exit

    def test_script_brain_streams_and_can_be_interrupted(self):
        from jarvis.streaming import Interrupted
        brain = selftest.ScriptBrain([["One.", "Two."]])
        got = []
        self.assertEqual(brain.ask("x", on_sentence=got.append), "One. Two.")
        self.assertEqual(got, ["One.", "Two."])

        def stop(_):
            raise Interrupted()
        with self.assertRaises(Interrupted):
            selftest.ScriptBrain([["One."]]).ask("x", on_sentence=stop)


if __name__ == "__main__":
    unittest.main()
