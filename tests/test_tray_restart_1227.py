"""27 Dec 07:33:57: the tray logged "Restart requested" and Jarvis never restarted."""
import logging
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jarvis import autostart, runtime


class Child:
    def __init__(self, pid):
        self.pid, self.stdout, self.returncode = pid, None, None

    def poll(self):
        return self.returncode

    def wait(self, timeout=None):
        return 0


def until(check, seconds=5.0):
    end = time.monotonic() + seconds
    while time.monotonic() < end and not check():
        time.sleep(0.01)
    return check()


class TrayRestart(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.started = []
        logging.getLogger("jarvis.autostart").disabled = True
        self.addCleanup(setattr, logging.getLogger("jarvis.autostart"), "disabled", False)

    def supervisor(self, **kw):
        def popen(*a, **k):
            self.started.append(Child(1000 + len(self.started)))
            return self.started[-1]

        def kill(pid):
            for child in self.started:
                if child.pid == pid:
                    child.returncode = 1

        s = autostart.Supervisor(popen=popen, kill=kw.pop("kill", kill), jarvis_lock=self.tmp / "jarvis.lock",
                                 log_path=self.tmp / "a.log", **kw)
        self.addCleanup(s.quit)
        return s

    def test_restart_replaces_a_jarvis_the_tray_did_not_start(self):
        held = [runtime.single_instance(self.tmp / "jarvis.lock")]  # one started by hand
        killed = []

        def kill(pid):
            killed.append(pid)
            if pid == 4321:
                held.pop().close()

        s = self.supervisor(kill=kill)
        s.is_jarvis = lambda pid: True
        with mock.patch.object(runtime, "lock_holder", lambda path=None: "4321" if held else None):
            s.start()
            self.assertTrue(until(lambda: s.status == "blocked"))
            s.restart()
            self.assertTrue(until(lambda: s.status == "running"), s.status)
        self.assertEqual(killed[0], 4321)

    def test_an_error_in_the_tray_icon_does_not_end_the_supervisor(self):
        calls = []

        def broken(status, text):
            calls.append(status)
            if len(calls) == 1:
                raise OSError("the icon could not be drawn")

        s = self.supervisor(on_status=broken, sleep=lambda seconds: None)
        s.start()
        self.assertTrue(until(lambda: len(self.started) >= 2 and s.status == "running"))
        s.restart()
        self.assertTrue(until(lambda: len(self.started) >= 3))


if __name__ == "__main__":
    unittest.main()
