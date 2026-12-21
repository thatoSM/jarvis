"""Stale-code notice and self-restart (jarvis/codewatch.py). No real restart happens: exit and Popen are faked."""
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

try:
    import test_commands  # noqa: F401  (python -m unittest discover tests: installs the fake Gemini before jarvis.tools is imported)
except ImportError:
    from tests import test_commands  # noqa: F401

from jarvis import codewatch  # noqa: E402


def make_tree():
    root = Path(tempfile.mkdtemp())
    (root / "jarvis").mkdir()
    (root / "jarvis" / "a.py").write_text("x = 1\n")
    (root / "requirements.txt").write_text("numpy\n")
    return root


class StaleTests(unittest.TestCase):
    def test_not_stale_until_a_file_changes_after_start(self):
        root = make_tree()
        codewatch.mark_started(root)
        self.assertFalse(codewatch.is_stale(root))
        newer = (root / "jarvis" / "a.py")
        os.utime(newer, (codewatch._started + 50, codewatch._started + 50))
        self.assertTrue(codewatch.is_stale(root))

    def test_a_new_file_counts_too(self):
        root = make_tree()
        codewatch.mark_started(root)
        new = root / "jarvis" / "b.py"
        new.write_text("y = 2\n")
        os.utime(new, (codewatch._started + 50, codewatch._started + 50))
        self.assertTrue(codewatch.is_stale(root))

    def test_missing_folder_never_raises(self):
        self.assertEqual(codewatch.snapshot(Path(tempfile.mkdtemp()) / "nope"), 0.0)


class WatchTests(unittest.TestCase):
    def run_watch(self, stale_values, idle=True):
        said, t = [], [0.0]
        calls = iter(range(len(stale_values) + 1))
        flags = list(stale_values)

        def stop():
            return next(calls) >= len(flags)

        def sleep(s):
            t[0] += s

        state = {"i": 0}

        def is_stale(root=None):
            v = flags[min(state["i"], len(flags) - 1)]
            state["i"] += 1
            return v

        with mock.patch.object(codewatch, "is_stale", is_stale), mock.patch.object(codewatch, "snapshot", lambda root=None: 123.0):
            codewatch.watch(said.append, idle=lambda: idle, sleep=sleep, clock=lambda: t[0], stop=stop)
        return said

    def test_says_it_once_when_stale_and_idle(self):
        said = self.run_watch([True] * 6)
        self.assertEqual(said, [codewatch.NOTICE])

    def test_silent_when_not_stale(self):
        self.assertEqual(self.run_watch([False] * 6), [])

    def test_silent_while_he_is_busy(self):
        self.assertEqual(self.run_watch([True] * 6, idle=False), [])

    def test_notice_has_no_wake_word(self):
        self.assertNotIn("jarvis", codewatch.NOTICE.lower())  # his own voice must not trigger himself


class RestartTests(unittest.TestCase):
    def test_supervised_exits_with_the_restart_code(self):
        exits = []
        with mock.patch.dict(os.environ, {"JARVIS_SUPERVISED": "1"}):
            codewatch.restart_now(["--wake"], popen=mock.Mock(), exit_=exits.append)
        self.assertEqual(exits, [codewatch.RESTART_EXIT])

    def test_by_hand_starts_a_new_process_with_the_same_options(self):
        popen, exits = mock.Mock(), []
        with mock.patch.dict(os.environ, {"JARVIS_SUPERVISED": ""}):
            codewatch.restart_now(["--wake", "--mute"], popen=popen, exit_=exits.append)
        cmd = popen.call_args.args[0]
        self.assertEqual(cmd[1:], ["-m", "jarvis", "--wake", "--mute"])
        self.assertEqual(exits, [0])

    def test_tool_asks_first_then_restarts_after_a_delay(self):
        from jarvis import confirm
        from jarvis.tools import restart
        asked = []
        confirm.set_confirmer(lambda q: asked.append(q) or True)
        confirm.begin_turn("restart yourself")
        with mock.patch.object(codewatch, "restart_soon") as soon:
            out = restart.restart_jarvis()
        self.assertEqual(len(asked), 1)
        soon.assert_called_once()
        self.assertIn("Restarting", out)

    def test_tool_says_no_means_no_restart(self):
        from jarvis import confirm
        from jarvis.tools import restart
        confirm.set_confirmer(lambda q: False)
        confirm.begin_turn("restart yourself")
        with mock.patch.object(codewatch, "restart_soon") as soon:
            restart.restart_jarvis()
        soon.assert_not_called()


if __name__ == "__main__":
    unittest.main()
