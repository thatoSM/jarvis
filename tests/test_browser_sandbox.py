"""Chrome always runs inside its sandbox: never --no-sandbox, never a second try without it."""
import sys
import tempfile
import types
import unittest
import unittest.mock
from pathlib import Path

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))  # CI has no audio library
from jarvis import config  # noqa: E402
from jarvis.browser import engine  # noqa: E402


class EveryStartAsksForTheSandbox(unittest.TestCase):
    """No browser needed: a pretend one that will not start shows every attempt that is made."""

    def test_both_windows_and_no_fallback(self):
        tries = []

        def refuse(**options):
            tries.append(options)
            raise OSError("sandbox would not start")

        chromium = types.SimpleNamespace(launch=refuse, launch_persistent_context=refuse)
        with unittest.mock.patch.object(engine, "_playwright", lambda: types.SimpleNamespace(chromium=chromium)), \
                unittest.mock.patch.object(config, "DATA_DIR", Path(tempfile.mkdtemp())):
            for hidden in (True, False):
                tries.clear()
                with self.assertRaises(engine.StartError) as failed:
                    engine.Session(hidden=hidden)
                self.assertIn("sandbox", str(failed.exception))
                self.assertIn("will not run it without", str(failed.exception))
                self.assertTrue(tries)
                self.assertEqual([t.get("chromium_sandbox") for t in tries], [True] * len(tries))


@unittest.skipUnless(sys.platform == "win32", "checks the real browser on Windows")
class RealLaunchArguments(unittest.TestCase):
    """Starts the real browser and asks it which arguments it was started with."""

    def test_no_sandbox_is_not_in_the_launch_arguments(self):
        try:
            import playwright  # noqa: F401
        except ImportError:
            self.skipTest("playwright is not installed")

        def arguments(page):
            return page.context.new_cdp_session(page).send("Browser.getBrowserCommandLine")["arguments"]

        def tellable(launcher, **options):
            return real(launcher, args=["--enable-automation"], **options)  # without it the browser will not list its arguments

        real = engine._launch
        self.addCleanup(engine.shutdown)
        with unittest.mock.patch.object(engine, "_launch", tellable), \
                unittest.mock.patch.object(config, "DATA_DIR", Path(tempfile.mkdtemp())), \
                unittest.mock.patch.object(config, "BROWSER_HEADLESS", False):
            for name in ("visible", "hidden-sandbox"):
                engine.close(name)  # one left open by an earlier test must not answer for this one
                got = engine.run(lambda: arguments(engine._session(name).page))
                self.assertTrue(any(a.startswith("--") for a in got), got)
                self.assertNotIn("--no-sandbox", got, name)
                engine.close(name)


if __name__ == "__main__":
    unittest.main()
