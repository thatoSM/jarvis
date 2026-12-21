"""Tray "Update Jarvis": pull, restart, confirm he is running again, roll back when he is not. No git, no tray."""
import os
import sys
import unittest

os.environ.setdefault("GEMINI_API_KEY", "test")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from jarvis import update  # noqa: E402


class FakeGit:
    def __init__(self, dirty="", old="aaa", new="bbb", pull_ok=True, changed=""):
        self.calls, self.dirty, self.head, self.new, self.pull_ok, self.changed = [], dirty, old, new, pull_ok, changed

    def __call__(self, *args):
        self.calls.append(args)
        if args[0] == "status":
            return 0, self.dirty, ""
        if args[0] == "rev-parse":
            return 0, self.head, ""
        if args[0] == "pull":
            if not self.pull_ok:
                return 1, "", "fatal: not possible to fast-forward"
            self.head = self.new
            return 0, "", ""
        if args[0] == "diff":
            return 0, self.changed, ""
        if args[0] == "reset":
            self.head = args[2]
            return 0, "", ""
        return 0, "", ""


class Clock:
    t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


class Update(unittest.TestCase):
    def go(self, git, running, pip=None):
        clock, restarts, lines = Clock(), [], []
        result = update.run_update(lambda: restarts.append(1), running, say=lines.append, git=git, pip=pip, sleep=clock.sleep, clock=clock, wait=60, stable=10)
        return result, restarts, lines

    def test_pull_restart_and_confirmed_running(self):
        git = FakeGit()
        (ok, sentence), restarts, _ = self.go(git, lambda: True)
        self.assertTrue(ok)
        self.assertIn("running again", sentence)
        self.assertEqual(len(restarts), 1)
        self.assertNotIn(("reset", "--hard", "aaa"), git.calls)

    def test_checks_run_only_after_a_successful_update(self):
        ran = []
        clock = Clock()
        update.run_update(lambda: None, lambda: True, git=FakeGit(), sleep=clock.sleep, clock=clock, after_ok=lambda: ran.append(1))
        self.assertEqual(ran, [1])
        update.run_update(lambda: None, lambda: False, git=FakeGit(), sleep=clock.sleep, clock=clock, wait=2, after_ok=lambda: ran.append(2))
        self.assertEqual(ran, [1])

    def test_already_up_to_date_does_not_restart(self):
        (ok, sentence), restarts, _ = self.go(FakeGit(new="aaa"), lambda: True)
        self.assertTrue(ok)
        self.assertIn("up to date", sentence)
        self.assertEqual(restarts, [])

    def test_local_changes_are_never_overwritten(self):
        git = FakeGit(dirty=" M jarvis/main.py")
        (ok, sentence), restarts, _ = self.go(git, lambda: True)
        self.assertFalse(ok)
        self.assertIn("not saved in git", sentence)
        self.assertEqual(restarts, [])
        self.assertFalse([c for c in git.calls if c[0] in ("pull", "reset")])

    def test_when_he_does_not_come_back_the_old_version_is_restored(self):
        git = FakeGit()
        states = iter([False] * 200 + [True] * 50)  # never up in the first minute, up after the rollback
        (ok, sentence), restarts, _ = self.go(git, lambda: next(states, True))
        self.assertFalse(ok)
        self.assertIn("put the old version back", sentence)
        self.assertIn(("reset", "--hard", "aaa"), git.calls)
        self.assertEqual(len(restarts), 2)

    def test_dies_again_after_a_moment_counts_as_not_back(self):
        calls = {"n": 0}

        def running():
            calls["n"] += 1
            return calls["n"] % 2 == 1  # up when first looked at, down 10 s later (a start-up crash)

        (ok, _s), _r, _l = self.go(FakeGit(), running)
        self.assertFalse(ok)

    def test_new_libraries_are_installed_and_a_failed_install_rolls_back(self):
        git = FakeGit(changed="jarvis/x.py\nrequirements.txt")
        (ok, sentence), restarts, _ = self.go(git, lambda: True, pip=lambda: False)
        self.assertFalse(ok)
        self.assertIn("libraries", sentence)
        self.assertEqual(restarts, [])
        self.assertIn(("reset", "--hard", "aaa"), git.calls)

    def test_pull_failure_is_one_sentence(self):
        (ok, sentence), _r, _l = self.go(FakeGit(pull_ok=False), lambda: True)
        self.assertFalse(ok)
        self.assertIn("fast-forward", sentence)


if __name__ == "__main__":
    unittest.main()
