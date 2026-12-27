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
    def run_watch(self, stale=True, idle=lambda: True, root=None, checks=6):
        said, restarts, t, n = [], [], [0.0], [0]

        def stop():
            n[0] += 1
            return n[0] > checks

        def sleep(s):
            t[0] += s

        with mock.patch.object(codewatch, "is_stale", lambda root=None: stale), \
                mock.patch.object(codewatch, "snapshot", lambda root=None: 123.0), mock.patch.object(codewatch, "_started", None):
            codewatch.watch(said.append, idle=idle, sleep=sleep, clock=lambda: t[0], stop=stop, root=root or make_tree(),
                            restart=lambda: restarts.append(1))
        return said, len(restarts)

    def test_says_so_once_and_restarts_when_stale_and_idle(self):
        self.assertEqual(self.run_watch(), ([codewatch.NOTICE], 1))

    def test_silent_when_not_stale(self):
        self.assertEqual(self.run_watch(stale=False), ([], 0))

    def test_waits_while_he_is_busy(self):
        self.assertEqual(self.run_watch(idle=lambda: False), ([], 0))

    def test_stays_on_the_old_code_when_the_new_one_does_not_load(self):
        root = make_tree()
        (root / "jarvis" / "a.py").write_text("def broken(:\n")
        said, restarts = self.run_watch(root=root)
        self.assertEqual((said, restarts), ([codewatch.BROKEN.format(file="a.py")], 0))

    def test_notice_has_no_wake_word(self):
        for text in (codewatch.NOTICE, codewatch.BROKEN, codewatch.PACKAGES):
            self.assertNotIn("jarvis", text.lower())  # his own voice must not trigger himself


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
