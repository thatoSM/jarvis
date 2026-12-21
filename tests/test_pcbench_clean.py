"""PR 8: the benchmark starts clean, uses unique text, and cleans up only its own files."""
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
os.environ.setdefault("GEMINI_API_KEY", "test")

import test_pcbench  # noqa: E402,F401  (installs the fake SDK first)
from jarvis.pcbench import env, run, tasks  # noqa: E402


class Tokens(unittest.TestCase):
    def test_every_run_gets_a_new_token(self):
        seen = {tasks.new_token() for _ in range(20)}
        self.assertEqual(len(seen), 20)

    def test_prompt_carries_the_token(self):
        t = tasks.new_token()
        notepad = next(x for x in tasks.TASKS if x.id == "notepad_type")
        self.assertIn(t, tasks.prompt_for(notepad, ""))

    def test_opening_apps_and_typing_in_new_tab_ask_nothing(self):
        for i in ("open_notepad", "notepad_type", "calc_add"):
            self.assertEqual(next(x for x in tasks.TASKS if x.id == i).asks, (0, 0), i)


class SavedTabs(unittest.TestCase):
    def test_refuses_to_start_when_notepad_has_saved_tabs(self):
        with mock.patch.object(env, "IS_WIN", True), mock.patch.object(env, "running_kill_images", return_value=[]), \
                mock.patch.object(env, "notepad_saved_tabs", return_value={"a.bin"}), \
                mock.patch.object(run, "prepare_env"), mock.patch("builtins.print") as pr:
            self.assertEqual(run.main(["--out", tempfile.mkdtemp()]), 2)
        self.assertIn("saved tab", " ".join(str(c.args[0]) for c in pr.call_args_list))

    def test_notepad_saved_tabs_reads_only_tab_files(self):
        d = Path(tempfile.mkdtemp())
        (d / "12345678-1234-1234-1234-123456789abc.bin").write_bytes(b"x")
        (d / "notes.txt").write_text("mine")
        with mock.patch.object(env, "notepad_state_dir", return_value=d):
            self.assertEqual(env.notepad_saved_tabs(), {"12345678-1234-1234-1234-123456789abc.bin"})
        self.assertTrue((d / "notes.txt").exists())


class LiveChoice(unittest.TestCase):
    def test_live_is_a_brain_choice(self):
        self.assertEqual(run.parse(["--brain", "live"]).brain, "live")


if __name__ == "__main__":
    unittest.main()
