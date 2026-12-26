"""Test modes leave nothing open. The Windows part (the job that ends helpers) runs for real in tests/windows_testmode_smoke.py."""
import contextlib
import io
import re
import unittest
from pathlib import Path
from unittest import mock

import test_commands  # noqa: F401  (fake SDK first)
from jarvis import testcleanup, testmode


class Windows:
    """The windows on a desktop: {handle: (title, class)}."""

    def __init__(self, **start):
        self.open, self.asks = {1: ("My essay - Notepad", "Notepad")}, set()

    def list(self):
        return [(h, *v) for h, v in self.open.items()]

    def close(self, hwnd):
        if hwnd not in self.asks:
            del self.open[hwnd]


class Clean(unittest.TestCase):
    def run_mode(self, body, ours=()):
        desk = Windows()
        real = testcleanup.Snapshot

        def snapshot(**_kw):
            return real(windows=desk.list, saved_tabs=lambda: False, close=desk.close, wait=lambda s: None, ours=lambda h: h in ours)
        out = io.StringIO()
        with mock.patch.object(testcleanup, "Snapshot", snapshot), mock.patch.object(testmode.runpy, "run_module", side_effect=lambda *a, **k: body(desk)), \
                contextlib.redirect_stdout(out), mock.patch.object(testmode, "end_together"), mock.patch.object(testmode.sys, "argv", ["x"]):
            code = testmode.main(["pcbench"])
        return desk, code, out.getvalue()

    def test_new_windows_close_and_yours_stay_however_the_test_ends(self):
        for end, code in ((None, 0), (SystemExit(3), 3), (SystemExit("no microphone"), 1), (KeyboardInterrupt(), 1)):
            def body(desk):
                desk.open.update({2: ("Calculator", "x"), 3: ("Practice page - Browser", "x"), 4: ("Downloads", "CabinetWClass")})
                if end:
                    raise end
            desk, got, said = self.run_mode(body, ours={3})
            self.assertEqual((list(desk.open), got), ([1], code), repr(end))
            self.assertIn("Calculator", said)

    def test_a_window_that_is_not_ours_or_asks_to_save_stays_and_is_named(self):
        def body(desk):
            desk.open.update({2: ("*notes - Notepad", "x"), 3: ("Mail", "x"), 4: ("Drawing - Paint", "x")})
            desk.asks.add(4)
        desk, _code, said = self.run_mode(body)
        self.assertEqual(list(desk.open), [1, 2, 3, 4])
        for name in ("notes", "Mail", "Drawing"):
            self.assertIn(name, said.split("Still open:")[1])

    def test_every_test_mode_of_run_ps1_goes_through_it(self):
        script = Path(__file__).parents[1].joinpath("run.ps1").read_text(encoding="utf-8")
        direct = set(re.findall(r"-m jarvis\.(?!testmode)([\w.]+)", script))
        tests = {"hearme", "realtest", "bench", "humantest", "humantest.realcheck", "pcbench", "daily30", "offline40", "modelbench", "checkall"}
        self.assertFalse(direct & tests)
        self.assertNotIn("-m jarvis --selftest", script)


if __name__ == "__main__":
    unittest.main()
