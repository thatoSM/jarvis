"""Master plan items 7 to 18: daily 30, local tasks, helium, GPU care, model bench, offline control, what Jarvis learns."""
import io
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path
from unittest import mock

import test_commands  # noqa: F401  (fake Gemini before jarvis.tools is imported)
from jarvis import (actionlog, brain, config, confirm, daily30, gpumanager, heliumbench, localcmd, localextra, memory,
                    mistakes, modelbench, offlinepc, offlinescreen, sight)
from jarvis.gpu import parse
from jarvis.tools import memory_tools, pc


def card(temp=50, used=500):
    return parse(f"NVIDIA GeForce GTX 1660 SUPER, {temp}, {used}, 6144\n")


class OwnDatabase(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        for obj, name, value in [(memory, "DB_PATH", self.dir / "t.db"), (memory, "_db", None),
                                 (config, "ACTION_LOG_FILE", self.dir / "a.jsonl"), (config, "MISTAKE_LOG_FILE", self.dir / "m.jsonl"),
                                 (config, "TEST_CASES_FILE", self.dir / "c.jsonl")]:
            p = mock.patch.object(obj, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.addCleanup(lambda: memory._db and memory._db.close())
        self.addCleanup(confirm.set_confirmer, None)
        self.addCleanup(actionlog.clear)
        actionlog.clear()


class HumantestEnrolment(unittest.TestCase):
    def test_room_tone_always_fits_the_clip(self):
        import numpy as np
        from jarvis.humantest import audio
        rng = np.random.default_rng(7)
        for n in (32379, 16001, 48013, 1):
            self.assertEqual(len(audio.room_tone((n + 1) / audio.RATE, rng)[:n]), n)


class Daily30(unittest.TestCase):
    def test_there_are_30_tasks_and_the_dry_run_meets_the_targets(self):
        self.assertEqual(len(daily30.TASKS), 30)
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(config, "DATA_DIR", Path(folder)), redirect_stdout(io.StringIO()):
            self.assertEqual(daily30.main(["--dry-run"]), 0)
            text = (Path(folder) / "daily30.md").read_text(encoding="utf-8")
        self.assertIn("| Unapproved risky actions | 0 | 0 |", text)
        self.assertIn("NOT TESTED", text)

    def test_the_offline_test_blocks_the_network_and_then_lets_go(self):
        import socket
        undo = daily30.block_network()
        try:
            with self.assertRaises(OSError):
                socket.create_connection(("example.com", 443), timeout=1)
        finally:
            undo()


class LocalTasks(OwnDatabase):
    def run_quietly(self, phrase, title="Lesson - Google Chrome", yes=False):
        keys, asked = [], []
        confirm.set_confirmer(lambda q: asked.append(q) or yes)
        with mock.patch.object(localextra, "send_keys", keys.append), mock.patch.object(sight, "foreground_title", lambda: title):
            confirm.begin_turn(phrase)
            try:
                return localcmd.try_local(phrase), keys, asked
            finally:
                confirm.end_turn()

    def test_shortcuts_run_without_a_model(self):
        self.assertEqual(self.run_quietly("new tab")[:2], ("New tab.", ["ctrl+t"]))

    def test_a_tab_with_unsaved_writing_asks_first(self):
        _reply, keys, asked = self.run_quietly("close tab", title="Draft email - Google Chrome")
        self.assertEqual(keys, [])
        self.assertEqual(len(asked), 1)

    def test_close_tab_does_nothing_outside_a_browser(self):
        self.assertEqual(self.run_quietly("close tab", title="Untitled - Notepad")[1], [])

    def test_keys_are_not_sent_at_a_password_window(self):
        self.assertEqual(self.run_quietly("new tab", title="Sign in - Password - Google Chrome")[1], [])

    def test_review_correct_and_delete_a_fact_by_voice(self):
        memory_tools.remember_fact("favourite colour", "green")
        self.assertIn("1, favourite colour is green", self.run_quietly("what do you know about me")[0])
        self.run_quietly("change fact 1 to blue", yes=False)
        self.assertIn(("favourite colour", "green"), memory.all_facts())
        self.run_quietly("change fact 1 to blue", yes=True)
        self.assertIn(("favourite colour", "blue"), memory.all_facts())
        self.run_quietly("forget fact 1", yes=True)
        self.assertEqual(memory.all_facts(), [])

    def test_history_and_undo_and_the_log_is_off(self):
        self.run_quietly("take a note buy milk")
        self.assertIn("saved a note", self.run_quietly("what did you do")[0])
        self.assertIn("Undone", self.run_quietly("undo that")[0])
        self.assertEqual(memory.db().execute("SELECT COUNT(*) FROM notes").fetchone()[0], 0)
        self.assertFalse(config.ACTION_LOG_FILE.exists())

    def test_mistake_log_is_opt_in_and_fix_that_saves_a_case(self):
        mistakes.note("open crome", "Opened Chromecast.")
        self.assertIn("off", self.run_quietly("that was wrong")[0])
        self.assertFalse(config.MISTAKE_LOG_FILE.exists())
        self.run_quietly("fix that, it should be open chrome")
        self.assertEqual(mistakes.cases()[0]["meant"], "open chrome")
        self.run_quietly("delete my logs", yes=False)
        self.assertTrue(config.TEST_CASES_FILE.exists())
        self.run_quietly("delete my logs", yes=True)
        self.assertFalse(config.TEST_CASES_FILE.exists())


class OfflineControl(unittest.TestCase):
    ELEMENTS = [(10, 10, "Button", "Save", "", "Notepad"), (20, 20, "Button", "Open", "", "Notepad"),
                (30, 30, "Button", "Open", "", "Paint")]

    def say(self, phrase):
        clicks = []
        with mock.patch.object(config, "PC_CONTROL", True), mock.patch.object(config, "FORCE_OFFLINE", True), \
                mock.patch.object(pc, "look_again", lambda: None), mock.patch.object(pc, "_elements", self.ELEMENTS), \
                mock.patch.object(pc, "pc_click", lambda x, y: clicks.append((x, y)) or "Clicked."):
            return offlinepc.run(phrase), clicks

    def test_only_one_exact_match_is_clicked(self):
        self.assertEqual(self.say("click save"), ("Clicked.", [(10, 10)]))
        self.assertEqual(self.say("click open")[1], [])
        self.assertEqual(self.say("click explode")[1], [])


class OfflineScreen(unittest.TestCase):
    def test_reads_window_text_then_ocr_and_says_when_unsure(self):
        good = "Question one what is the capital of Lesotho"
        self.assertIn("capital of Lesotho", offlinescreen.read(ui=lambda: good, ocr=lambda: "", title=lambda: "Quiz"))
        self.assertIn("capital of Lesotho", offlinescreen.read(ui=lambda: "OK", ocr=lambda: good, title=lambda: "Quiz"))
        self.assertEqual(offlinescreen.read(ui=lambda: "a ~ |", ocr=lambda: "", title=lambda: "Quiz"), offlinescreen.UNSURE)

    def test_never_reads_a_bank_or_password_window(self):
        read = []
        out = offlinescreen.read(ui=lambda: read.append(1) or "", ocr=lambda: "", title=lambda: "FNB Online Banking")
        self.assertTrue(out.startswith("I did not look"))
        self.assertEqual(read, [])


class GpuCare(unittest.TestCase):
    def test_room_heat_and_games_decide(self):
        self.assertTrue(gpumanager.fits("llama3.2:3b", card(), gaming=False)[0])
        self.assertFalse(gpumanager.fits("qwen3.5:4b", card(used=3000), gaming=False)[0])
        self.assertFalse(gpumanager.fits("llama3.2:3b", card(temp=83), gaming=False)[0])
        self.assertFalse(gpumanager.fits("llama3.2:3b", card(), gaming=True)[0])
        self.assertTrue(gpumanager.game_running(query=lambda: 3))
        self.assertFalse(gpumanager.game_running(query=lambda: 5))


class Helium(unittest.TestCase):
    def test_off_by_default(self):
        self.assertFalse(config.HELIUM)

    def test_hard_questions_try_helium_and_fall_back_to_flash_lite(self):
        used = []
        b = brain.GeminiBrain.__new__(brain.GeminiBrain)
        b.model, b.clock, b._fallback_until, b.sleep = config.GEMINI_MODEL, lambda: 0.0, 0.0, lambda s: None
        b._use = lambda model: setattr(b, "model", model)

        def once(text, on_sentence, timings):
            used.append(b.model)
            if b.model == config.HELIUM_MODEL:
                raise RuntimeError("404 model not found")
            return "x is 8"
        b._ask_once = once
        with mock.patch.object(config, "HELIUM", True):
            self.assertEqual(b.ask("solve 3x + 7 = 31 step by step"), "x is 8")
        self.assertEqual(used, [config.HELIUM_MODEL, config.GEMINI_FALLBACK_MODEL])
        self.assertEqual(b.model, config.GEMINI_MODEL)

    def test_benchmark_scores_known_answers(self):
        rows = heliumbench.run(["m"], ask=lambda model, q, image=None: "408", make_picture=lambda q: b"")
        self.assertEqual(rows[0][2], 1)
        self.assertIn("| m | text | 1/6 |", heliumbench.report(rows))


class ModelBench(unittest.TestCase):
    def test_scores_tools_and_honesty_without_running_anything(self):
        def chat(model, messages, tools=None):
            if tools:
                return {"message": {"tool_calls": [{"function": {"name": "open_app", "arguments": {"app_name": "notepad"}}}]}}
            return {"message": {"content": "I can't know that."}}
        row = modelbench.measure("m", ["a tool"], chat=chat, read_gpu=lambda: None)
        self.assertEqual((row["tools"], row["honest"]), ("1/10", "5/5"))

    def test_asks_before_a_download_and_keeps_8_gb_free(self):
        asked = []
        self.assertFalse(modelbench.may_download("m", 4.0, set(), 11.0, ask=asked.append, say=lambda s: None))
        self.assertEqual(asked, [])
        self.assertFalse(modelbench.may_download("m", 4.0, set(), 100.0, ask=lambda q: "", say=lambda s: None))


if __name__ == "__main__":
    unittest.main()
