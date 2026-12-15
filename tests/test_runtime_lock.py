"""One Jarvis at a time (OS file lock that dies with the process) and quiet startup. Real subprocesses, no audio."""
import os
import pathlib
import signal
import subprocess
import sys
import tempfile
import time
import unittest
from unittest import mock

ROOT = pathlib.Path(__file__).resolve().parent.parent

HOLDER = """
import sys, time
sys.path.insert(0, {root!r})
from jarvis import runtime
keep = runtime.single_instance({path!r})
print("locked", flush=True)
time.sleep(60)
"""


def start_holder(path):
    proc = subprocess.Popen([sys.executable, "-c", HOLDER.format(root=str(ROOT), path=str(path))],
                            stdout=subprocess.PIPE, text=True)
    assert proc.stdout.readline().strip() == "locked"
    return proc


class LockTests(unittest.TestCase):
    def setUp(self):
        from jarvis import runtime
        self.runtime = runtime
        self.path = pathlib.Path(tempfile.mkdtemp()) / "data" / "jarvis.lock"

    def test_second_copy_is_refused_with_a_clear_message(self):
        holder = start_holder(self.path)
        self.addCleanup(holder.kill)
        with self.assertRaises(self.runtime.AlreadyRunning):
            self.runtime.single_instance(self.path)
        with self.assertRaises(SystemExit) as stop:
            self.runtime.exit_if_already_running(self.path)
        message = str(stop.exception)
        self.assertIn("already running", message)
        # says which process holds it (on Windows a venv's python.exe is a launcher, so its pid is not holder.pid)
        self.assertRegex(message, r"process id \d+")
        self.assertIn("Task Manager", message)

    def test_a_crashed_jarvis_never_blocks_the_next_start(self):
        holder = start_holder(self.path)
        holder.kill()  # like ending python.exe in Task Manager: no chance to clean up
        holder.wait()
        lock = self.runtime.single_instance(self.path)  # the lock file is still on disk, but nobody holds it
        self.assertTrue(self.path.exists())
        lock.close()

    def test_a_leftover_file_with_a_dead_pid_is_not_a_lock(self):
        self.path.parent.mkdir(parents=True)
        self.path.write_bytes(b"\0" * 16 + b"999999".ljust(16, b"\0"))
        self.runtime.single_instance(self.path).close()

    def test_lock_is_released_on_a_clean_close_too(self):
        first = self.runtime.single_instance(self.path)
        first.close()
        self.runtime.single_instance(self.path).close()


class EveryModeIsLockedTests(unittest.TestCase):
    def run_main(self, argv):
        from jarvis import main
        calls = []
        with mock.patch.object(sys, "argv", ["jarvis", *argv]), \
                mock.patch.object(main.runtime, "exit_if_already_running", side_effect=lambda: calls.append("lock") or sys.exit("stop")), \
                self.assertRaises(SystemExit):
            main.main()
        return calls

    def test_wake_voice_and_text_with_a_voice_all_take_the_lock(self):
        for argv in (["--wake"], ["--voice"], [], ["--voice", "--mute"], ["--selftest"]):
            self.assertEqual(self.run_main(argv), ["lock"], argv)

    def test_silent_text_mode_and_latency_do_not_need_it(self):
        from jarvis import main
        with mock.patch.object(main, "Brain", side_effect=RuntimeError("stop here")), \
                mock.patch.object(main.runtime, "exit_if_already_running") as lock, \
                mock.patch.object(sys, "argv", ["jarvis", "--mute"]), self.assertRaises(RuntimeError):
            main.main()
        lock.assert_not_called()


class QuietStartupTests(unittest.TestCase):
    def run_python(self, code):
        return subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r})\n" + code],
                              capture_output=True, text=True, env={**os.environ, "PYTHONWARNINGS": ""})

    def test_known_noise_is_hidden_and_everything_else_still_shows(self):
        out = self.run_python(
            "import warnings, jarvis\n"
            "warnings.warn('You are sending unauthenticated requests to the HF Hub. Set HF_TOKEN')\n"
            "warnings.warn('dropout option adds dropout after all but last recurrent layer')\n"
            "warnings.warn('torch.nn.utils.weight_norm is deprecated')\n"
            "warnings.warn('`torch.jit.script` is deprecated')\n"
            "warnings.warn('a warning you should see')\n"
            "import os; print(os.environ['HF_HUB_DISABLE_TELEMETRY'])")
        self.assertEqual(out.stdout.strip(), "1")
        self.assertIn("a warning you should see", out.stderr)
        for hidden in ("HF_TOKEN", "dropout", "weight_norm", "jit"):
            self.assertNotIn(hidden, out.stderr)

    def test_real_errors_are_never_hidden(self):
        out = self.run_python("import jarvis\nraise RuntimeError('a real failure about dropout and HF_TOKEN')")
        self.assertNotEqual(out.returncode, 0)
        self.assertIn("a real failure", out.stderr)

    def test_your_own_setting_wins(self):
        out = subprocess.run([sys.executable, "-c", f"import sys; sys.path.insert(0, {str(ROOT)!r})\nimport jarvis, os; print(os.environ['HF_HUB_DISABLE_TELEMETRY'])"],
                             capture_output=True, text=True, env={**os.environ, "HF_HUB_DISABLE_TELEMETRY": "0"})
        self.assertEqual(out.stdout.strip(), "0")


if __name__ == "__main__":
    unittest.main()
