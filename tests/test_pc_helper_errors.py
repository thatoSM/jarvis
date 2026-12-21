"""Helper failures are explained (real error in the step log), the helper starts at launch, a closed helper is noticed fast,
and the prompt sends facts to web search. Fake clients only: no Windows, no real server."""
import csv
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "e.db")
os.environ["PC_CONTROL"] = "1"

from jarvis import config, pcmcp  # noqa: E402
from jarvis.tools import pc  # noqa: E402


class DeadClient:
    def call(self, name, args=None, timeout=None):
        raise pcmcp.PcError("Snapshot failed: connection closed")


class ErrorLogTests(unittest.TestCase):
    def test_the_real_error_reaches_the_screen_and_the_csv(self):
        log = Path(tempfile.mkdtemp()) / "pc-steps.csv"
        pcmcp.install(DeadClient())
        with mock.patch.object(config, "PC_STEP_LOG", log), mock.patch("builtins.print") as shown:
            out = pc._call("Snapshot", {})
            pc._log_step("look", ok=not out.startswith("PC control failed"))
        printed = " ".join(str(c.args[0]) for c in shown.call_args_list)
        self.assertIn("connection closed", printed)
        rows = list(csv.DictReader(open(log, encoding="utf-8")))
        self.assertEqual(rows[0]["ok"], "0")
        self.assertIn("connection closed", rows[0]["error"])

    def test_an_old_log_without_the_error_column_is_kept_not_corrupted(self):
        folder = Path(tempfile.mkdtemp())
        log = folder / "pc-steps.csv"
        log.write_text("time,step,action_s,screen_s,total_s,ok\n2026-01-01,look,0,1,1,1\n", encoding="utf-8")
        with mock.patch.object(config, "PC_STEP_LOG", log), mock.patch("builtins.print"):
            pc._log_step("look", ok=True)
        self.assertTrue((folder / "pc-steps-old.csv").exists())
        self.assertEqual(open(log, encoding="utf-8").readline().strip().split(",")[-1], "error")

    def test_an_error_does_not_leak_into_the_next_step(self):
        log = Path(tempfile.mkdtemp()) / "s.csv"
        pcmcp.install(DeadClient())
        with mock.patch.object(config, "PC_STEP_LOG", log), mock.patch("builtins.print"):
            pc._call("Snapshot", {})
            pc._log_step("look", ok=False)
            pc._log_step("look 2", ok=True)
        rows = list(csv.DictReader(open(log, encoding="utf-8")))
        self.assertEqual(rows[1]["error"], "")


class WarmUpTests(unittest.TestCase):
    def test_warm_up_starts_the_helper_in_the_background(self):
        started = []

        class Fake:
            def start(self):
                started.append(1)

        pcmcp.install(Fake())
        pcmcp.warm_up()
        for _ in range(50):
            if started:
                break
            time.sleep(0.05)
        self.assertEqual(started, [1])

    def test_a_failed_warm_up_is_reported_not_raised(self):
        class Broken:
            def start(self):
                raise pcmcp.PcError("no uv")

        pcmcp.install(Broken())
        with mock.patch("builtins.print") as shown:
            pcmcp.warm_up()
            time.sleep(0.3)
        self.assertIn("no uv", " ".join(str(c.args[0]) for c in shown.call_args_list))


class AliveTests(unittest.TestCase):
    def test_a_client_that_never_started_is_not_alive(self):
        self.assertFalse(pcmcp.McpClient(command=["x"])._alive())


class PromptTests(unittest.TestCase):
    def test_facts_go_to_web_search_and_misheard_names_are_retried(self):
        text = config.PC_PROMPT
        self.assertIn("web_search FIRST", text)
        self.assertIn("similar-sounding", text)


class WindowsFlagSource(unittest.TestCase):
    def test_pcmcp_hides_its_own_uv_probe(self):
        self.assertIn("creationflags=NO_WINDOW", Path(pcmcp.__file__).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
