"""The 3D core: every way back to the old one, and the Earth pictures that travel outside the page."""
import os
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import appwindow, config

HERE = Path(__file__).resolve().parent


class WayBack(unittest.TestCase):
    @unittest.skipUnless(shutil.which("node"), "needs Node.js")
    def test_every_way_back_to_the_old_core(self):
        done = subprocess.run(["node", str(HERE / "hud_core_check.js")], capture_output=True, text=True, timeout=120)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_the_setting_in_env_reaches_the_page(self):
        with mock.patch.dict(os.environ, {"HUD_CORE": "old"}):
            self.assertIn('window.HUD_CORE="old";', appwindow.page())
        with mock.patch.dict(os.environ, {"HUD_CORE": ""}):
            self.assertNotIn('window.HUD_CORE="old";', appwindow.page())

    def test_going_back_writes_one_log_line(self):
        with tempfile.TemporaryDirectory() as folder, mock.patch.object(config, "ROOT", Path(folder)):
            appwindow.Api().core_fallback("too slow for 3 seconds")
            lines = (Path(folder) / "logs" / "app.log").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(lines), 1)
        self.assertIn("old core on: too slow for 3 seconds", lines[0])


class Earth(unittest.TestCase):
    def test_four_pictures_come_outside_the_page_which_stays_small_enough_to_load(self):
        maps = appwindow.Api().earth_maps()
        self.assertEqual(sorted(maps), ["brc", "day", "night", "wat"])
        self.assertTrue(all(v.startswith("data:image/") for v in maps.values()))
        page = appwindow.page()
        self.assertNotIn(maps["day"][-200:], page)
        # WebView2 takes a page of about 2 MB of text at most, counted two bytes a letter
        self.assertLess(len(page) * 2, 2 * 1024 * 1024)


if __name__ == "__main__":
    unittest.main()
