"""Autostart: supervisor restarts, tray menu, logging under pythonw, and a REAL supervisor process that is started
twice (single instance) and then stopped. Named to sort after test_commands (it imports jarvis.brain for the
Gemini -> Ollama part)."""
import json
import os
import pathlib
import subprocess
import sys
import tempfile
import threading
import time
import types
import unittest
from unittest import mock

try:
    import test_commands  # noqa: F401  (python -m unittest discover tests)
except ImportError:
    from tests import test_commands  # noqa: F401

from jarvis import autostart, runtime  # noqa: E402
from jarvis import brain as brain_module  # noqa: E402

ROOT = pathlib.Path(__file__).resolve().parent.parent


class FakeChild:
    _pid = 1000

    def __init__(self, code=None):
        FakeChild._pid += 1
        self.pid, self.returncode = FakeChild._pid, code

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return self.returncode


class SupervisorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = pathlib.Path(tempfile.mkdtemp())
        self.children, self.killed, self.statuses = [], [], []

    def make(self, **kw):
        def popen(cmd, **kwargs):
            self.last_cmd = cmd
            child = self.children.pop(0) if self.children else FakeChild()
            return child
        sup = autostart.Supervisor(popen=popen, kill=lambda pid: self.killed.append(pid), sleep=lambda s: None,
                                   jarvis_lock=self.tmp / "jarvis.lock", log_path=self.tmp / "autostart.log",
                                   on_status=lambda s, t: self.statuses.append(s), **kw)
        return sup

    def wait_for(self, sup, status, timeout=3):
        end = time.time() + timeout
        while sup.status != status and time.time() < end:
            time.sleep(0.01)
        self.assertEqual(sup.status, status)

    def test_starts_jarvis_in_wake_mode_without_a_console(self):
        sup = self.make()
        sup.start()
        self.wait_for(sup, "running")
        self.assertEqual(self.last_cmd[1:], ["-m", "jarvis", "--wake", "--dashboard"])
        sup.quit()
        self.assertEqual(self.killed, [FakeChild._pid])  # Quit really stops the child (and its tree)

    def test_a_crash_restarts_and_a_clean_exit_does_not(self):
        crash, clean = FakeChild(code=1), FakeChild(code=0)
        self.children = [crash, clean]
        with mock.patch.object(autostart, "BACKOFF", (0, 0, 0, 0, 0)):
            sup = self.make()
            sup.start()
            self.wait_for(sup, "stopped")  # crash -> "waiting" -> second child exits with 0 -> stopped
        self.assertIn("waiting", self.statuses)
        sup.quit()

    def test_restart_request_exit_code_restarts_at_once_without_counting_a_crash(self):
        from jarvis import codewatch
        self.children = [FakeChild(code=codewatch.RESTART_EXIT), FakeChild(code=0)]
        sup = self.make()  # no BACKOFF patch: a "crash" would wait seconds, a restart request must not
        sup.start()
        self.wait_for(sup, "stopped")
        self.assertEqual(sup.fast_crashes, 0)
        self.assertNotIn("waiting", self.statuses)
        sup.quit()

    def test_gives_up_after_repeated_fast_crashes_and_restart_resets_it(self):
        self.children = [FakeChild(code=1) for _ in range(autostart.MAX_FAST_CRASHES)]
        with mock.patch.object(autostart, "BACKOFF", (0, 0, 0, 0, 0)):
            sup = self.make()
            sup.start()
            self.wait_for(sup, "stopped")
            self.assertEqual(sup.fast_crashes, autostart.MAX_FAST_CRASHES)
            sup.restart()
            self.wait_for(sup, "running")  # started again, counter reset
            self.assertEqual(sup.fast_crashes, 0)
            sup.quit()

    def test_after_many_crashes_he_still_tries_again_later(self):
        self.children = [FakeChild(code=1) for _ in range(autostart.MAX_FAST_CRASHES)]
        with mock.patch.object(autostart, "BACKOFF", (0, 0, 0, 0, 0)), mock.patch.object(autostart, "SLOW_RETRY", 0.05):
            sup = self.make()
            sup.start()
            self.wait_for(sup, "stopped")  # WHY: "running" is there from the first child, long before the last crash
            self.wait_for(sup, "running")
        self.assertIn("stopped", self.statuses)
        sup.quit()

    def test_does_not_start_a_second_jarvis_if_one_is_running(self):
        holder = runtime.single_instance(self.tmp / "jarvis.lock")  # "you started Jarvis by hand"
        self.addCleanup(holder.close)
        sup = self.make()
        # the same process holds the lock here, and a second lock on one file in one process is allowed on Linux,
        # so test the decision directly with lock_holder patched
        with mock.patch.object(autostart, "BLOCKED_RETRY", 0.02):
            with mock.patch.object(runtime, "lock_holder", return_value="4242"):
                sup.start()
                self.wait_for(sup, "blocked")
                time.sleep(0.1)
                self.assertEqual(self.statuses.count("blocked"), 1, "said once")
            holder.close()
            self.wait_for(sup, "running")  # the other one closed (a test ended): he is back by himself
        sup.quit()

    def test_restart_replaces_the_child(self):
        sup = self.make()
        sup.start()
        self.wait_for(sup, "running")
        first = sup.child.pid
        sup.restart()
        end = time.time() + 3
        while (sup.child is None or sup.child.pid == first) and time.time() < end:
            time.sleep(0.01)
        self.assertNotEqual(sup.child.pid, first)
        self.assertIn(first, self.killed)
        sup.quit()


class TrayTests(unittest.TestCase):
    def test_menu_has_the_three_items_and_they_work(self):
        items = []
        stopped = []

        class Icon:
            def __init__(self, name, image, title):
                self.icon, self.title, self.menu = image, title, None

            def run(self):
                pass

            def stop(self):
                stopped.append(True)

        fake = types.SimpleNamespace(
            Icon=Icon, Menu=lambda *a: list(a),
            MenuItem=lambda text, action, checked=None: items.append(text) or (text, action))
        sup = mock.Mock()
        opened = []
        # game mode's own menu line depends on a setting another test may have left behind: fix it, so this file passes on its own
        with mock.patch.object(autostart.features, "on", lambda name: name != "rules"):
            autostart.run_tray(sup, pystray=fake, image_factory=lambda status="running": status, opener=lambda: opened.append(1))
        self.assertEqual(items, ["Open Jarvis", "Do not disturb", "Open log", "Restart Jarvis", "Update Jarvis", "Show captions", "Quit"])
        sup.start.assert_called_once()

    def test_menu_actions_call_the_supervisor(self):
        menu = {}
        icons = []

        class Icon:
            def __init__(self, *a):
                self.menu = None
                icons.append(self)

            def run(self):
                pass

            def stop(self):
                menu["stopped"] = True

        fake = types.SimpleNamespace(Icon=Icon, Menu=lambda *a: dict(a), MenuItem=lambda t, a, checked=None: (t, a))
        sup, opened = mock.Mock(), []
        autostart.run_tray(sup, pystray=fake, image_factory=lambda status="running": status, opener=lambda: opened.append(1))
        actions = icons[0].menu
        actions["Open log"](icons[0])
        actions["Restart Jarvis"](icons[0])
        actions["Quit"](icons[0])
        self.assertEqual(opened, [1])
        sup.restart.assert_called_once()
        sup.quit.assert_called_once()
        self.assertTrue(menu["stopped"])

    def test_icon_image_is_drawn_for_every_status(self):
        try:
            import PIL  # noqa: F401
        except ImportError:
            self.skipTest("Pillow not installed")
        for status in autostart.COLORS:
            self.assertEqual(autostart.make_icon_image(status).size, (64, 64))


class LoggingTests(unittest.TestCase):
    def test_prints_go_to_the_log_when_there_is_no_console(self):
        path = pathlib.Path(tempfile.mkdtemp()) / "logs" / "autostart.log"
        out, err = sys.stdout, sys.stderr
        try:
            autostart.setup_logging(path, capture_prints=True)  # like pythonw: stdout is replaced
            print("hello from jarvis")
            print("bad thing", file=sys.stderr)
        finally:
            sys.stdout, sys.stderr = out, err
            for h in autostart.log.handlers:
                h.flush()
        text = path.read_text(encoding="utf-8")
        self.assertIn("hello from jarvis", text)
        self.assertIn("ERROR bad thing", text)

    def test_log_is_size_limited(self):
        path = pathlib.Path(tempfile.mkdtemp()) / "autostart.log"
        autostart.setup_logging(path, capture_prints=False)
        handler = autostart.log.handlers[0]
        self.assertEqual(handler.maxBytes, 512 * 1024)
        self.assertEqual(handler.backupCount, 2)


class RealProcessTests(unittest.TestCase):
    """A real supervisor with a harmless sleeping 'Jarvis': single instance, then --stop kills everything."""

    def env(self, tmp):
        env = dict(os.environ)
        env.update(JARVIS_AUTOSTART_LOG=str(tmp / "autostart.log"), JARVIS_AUTOSTART_LOCK=str(tmp / "sup.lock"),
                   JARVIS_LOCK=str(tmp / "jarvis.lock"),
                   JARVIS_AUTOSTART_CMD=json.dumps([sys.executable, "-c", "import time; time.sleep(120)"]))
        return env

    def run_module(self, *args, env):
        return [sys.executable, "-m", "jarvis.autostart", *args]

    def test_single_instance_and_stop(self):
        import psutil
        tmp = pathlib.Path(tempfile.mkdtemp())
        env = self.env(tmp)
        first = subprocess.Popen(self.run_module("--no-tray", env=env), cwd=ROOT, env=env)
        self.addCleanup(lambda: first.poll() is None and first.kill())
        log = tmp / "autostart.log"
        end = time.time() + 20
        while time.time() < end and not (log.exists() and "Started Jarvis" in log.read_text(encoding="utf-8")):
            time.sleep(0.2)
        self.assertIn("Started Jarvis", log.read_text(encoding="utf-8"))
        # On Windows a venv's python.exe is a launcher that starts the real python, so there can be several processes
        # per Jarvis: find the sleeping stand-in Jarvis by its command line instead of counting children.
        def sleepers():
            found = []
            for proc in psutil.Process(first.pid).children(recursive=True):
                try:
                    if "time.sleep(120)" in " ".join(proc.cmdline()):
                        found.append(proc)
                except psutil.Error:
                    pass
            return found
        kids = sleepers()
        self.assertTrue(kids, "the supervisor did not start its Jarvis")

        second = subprocess.run(self.run_module("--no-tray", env=env), cwd=ROOT, env=env, timeout=30)
        self.assertEqual(second.returncode, 0)
        self.assertIn("already running", log.read_text(encoding="utf-8"))

        stop = subprocess.run(self.run_module("--stop", env=env), cwd=ROOT, env=env, capture_output=True, text=True, timeout=30)
        self.assertIn("Stopped the Jarvis autostart", stop.stdout)
        first.wait(timeout=15)
        end = time.time() + 8
        while time.time() < end and any(k.is_running() and k.status() != psutil.STATUS_ZOMBIE for k in kids):
            time.sleep(0.1)
        self.assertFalse([k for k in kids if k.is_running() and k.status() != psutil.STATUS_ZOMBIE], "Jarvis survived --stop")

    def test_stop_when_nothing_runs(self):
        tmp = pathlib.Path(tempfile.mkdtemp())
        self.assertIn("not running", autostart.stop_running(tmp / "none.lock"))


class GeminiDownFallbackTests(unittest.TestCase):
    """Gemini unreachable -> Ollama answers automatically, and Gemini is not retried on every question."""

    class Backend:
        def __init__(self, name, fail=False):
            self.name, self.fail, self.calls = name, fail, 0

        def load_history(self):
            pass

        def ask(self, text, on_sentence=None, timings=None):
            self.calls += 1
            if self.fail:
                raise RuntimeError("no network")
            return f"{self.name} says hi"

    def make(self, gemini, ollama, check_online=None):
        brain = object.__new__(brain_module.Brain)
        brain.backends, brain.active = [gemini, ollama], "gemini"
        brain.asked_last_turn = brain.saved_last_turn = False
        brain.timings, brain._down, self.now = {}, {}, [100.0]
        brain.clock = lambda: self.now[0]
        brain.notice = lambda m: self.notices.append(m)
        return brain

    def setUp(self):
        from jarvis import offline
        self.addCleanup(offline.set_offline, False)  # "offline" must not stay on for the tests that run after this one
        self.notices = []
        patcher = mock.patch.object(brain_module.memory, "save_message")
        patcher.start()
        self.addCleanup(patcher.stop)

    def test_falls_back_then_skips_gemini_for_a_minute_then_tries_it_again(self):
        gemini, ollama = self.Backend("gemini", fail=True), self.Backend("ollama")
        brain = self.make(gemini, ollama)
        self.assertEqual(brain.ask("one"), "ollama says hi")
        self.assertEqual(gemini.calls, 1)
        self.assertTrue(any("gemini failed" in n for n in self.notices))
        self.assertEqual(brain.ask("two"), "ollama says hi")
        self.assertEqual(gemini.calls, 1)  # no second wait for a timeout
        self.now[0] += brain_module.Brain.DOWN_SECONDS + 1
        gemini.fail = False
        self.assertEqual(brain.ask("three"), "gemini says hi")  # internet is back
        self.assertEqual(brain.active, "gemini")

    def test_if_everything_is_down_it_still_tries_everything(self):
        gemini, ollama = self.Backend("gemini", fail=True), self.Backend("ollama", fail=True)
        brain = self.make(gemini, ollama)
        with self.assertRaises(RuntimeError):
            brain.ask("one")
        with self.assertRaises(RuntimeError):
            brain.ask("two")
        self.assertEqual((gemini.calls, ollama.calls), (2, 2))

    def test_start_without_internet_begins_with_ollama(self):
        with mock.patch.object(brain_module.config, "GEMINI_API_KEY", "k"), \
                mock.patch.object(brain_module, "GeminiBrain", lambda: self.Backend("gemini")), \
                mock.patch.object(brain_module, "OllamaBrain", lambda: self.Backend("ollama")), \
                mock.patch("builtins.print") as shown:
            brain = brain_module.Brain(check_online=lambda: False)
            self.assertEqual(brain.active, "ollama")
            self.assertEqual(brain.ask("hi"), "ollama says hi")
            self.assertTrue(any("offline model" in str(c) for c in shown.call_args_list))
            online = brain_module.Brain(check_online=lambda: True)
            self.assertEqual(online.ask("hi"), "gemini says hi")


if __name__ == "__main__":
    unittest.main()
