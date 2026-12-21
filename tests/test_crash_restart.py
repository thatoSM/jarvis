"""After a crash the supervisor restarts Jarvis, who says ONE sorry sentence and not the start-up summary."""
import os
import pathlib
import sys
import tempfile
import time
import unittest
from unittest import mock

os.environ.setdefault("GEMINI_API_KEY", "test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import test_commands  # noqa: F401,E402  (loads the fake Gemini before jarvis.main)
from jarvis import autostart, codewatch, main  # noqa: E402
from test_tray_autostart import FakeChild  # noqa: E402


class CrashRestart(unittest.TestCase):
    def run_children(self, codes):
        tmp = pathlib.Path(tempfile.mkdtemp())
        envs, kids = [], [FakeChild(code=c) for c in codes]

        def popen(cmd, **kw):
            envs.append(kw["env"])
            return kids.pop(0) if kids else FakeChild()
        with mock.patch.object(autostart, "BACKOFF", (0, 0, 0, 0, 0)):
            sup = autostart.Supervisor(popen=popen, kill=lambda pid: None, sleep=lambda s: None, jarvis_lock=tmp / "l", log_path=tmp / "a.log")
            sup.start()
            end = time.time() + 3
            while len(envs) < len(codes) + 1 and time.time() < end:
                time.sleep(0.01)
            sup.quit()
        return envs

    def test_flag_is_set_after_a_crash_only(self):
        envs = self.run_children([1, 0])
        self.assertNotIn("JARVIS_AFTER_CRASH", envs[0])
        self.assertEqual(envs[1].get("JARVIS_AFTER_CRASH"), "1")

    def test_not_set_after_a_planned_restart(self):
        envs = self.run_children([codewatch.RESTART_EXIT, 0])
        self.assertNotIn("JARVIS_AFTER_CRASH", envs[1])

    def test_only_the_sorry_sentence_is_said_once(self):
        spoken = []
        speaker = mock.Mock(speak=spoken.append, wait=lambda: None)
        with mock.patch.dict(os.environ, {"JARVIS_AFTER_CRASH": "1"}), mock.patch("jarvis.dashboard.checks.urgent_summary") as summary:
            main.announce_dashboard(mock.Mock(), speaker)
            main.announce_dashboard(mock.Mock(), speaker)  # a second call (next loop) must stay silent about the crash
        self.assertEqual(spoken[0], "Sorry, I restarted, please ask again.")
        summary.assert_called()  # the second call is the normal path
        self.assertEqual(spoken.count("Sorry, I restarted, please ask again."), 1)


if __name__ == "__main__":
    unittest.main()
