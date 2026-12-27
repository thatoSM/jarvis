"""HUD V2: the voice meter, the panels' data, calm, and a page that fetches nothing."""
import json
import time
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import appwindow, config, hudpanels, jobs, privacy


class Panels(unittest.TestCase):
    def setUp(self):
        self.clean()
        self.addCleanup(self.clean)

    def clean(self):
        for name in ("hud-research.json", "timers.json", "app.json"):
            (config.DATA_DIR / name).unlink(missing_ok=True)

    def test_loudness_crosses_to_the_app_and_goes_stale(self):
        hudpanels.levels_file().unlink(missing_ok=True)
        hudpanels._reader = None
        self.assertEqual(hudpanels.levels()["mic"], 0.0)
        memory = hudpanels._open()
        hudpanels.write_levels(memory, 0.25, 0.75)
        self.assertEqual({k: v for k, v in appwindow.Api().levels().items() if k in ("mic", "voice")}, {"mic": 0.25, "voice": 0.75})
        self.assertEqual(hudpanels.levels(time.time() + 2)["voice"], 0.0)
        memory.close()
        hudpanels._reader.close()
        hudpanels._reader = None

    def test_research_shows_its_stage_and_sources_and_then_leaves(self):
        job = jobs.Job("solar panels in Gauteng", True, 5)
        job.status = "running"
        job.sources.append(("A page", "https://www.example.org/a", "text that stays private"))
        job.check("reading 6 pages")
        found = appwindow.Api().hud()["research"]
        self.assertEqual((found["step"], found["sources"]), ("reading 6 pages", [{"title": "A page", "site": "example.org"}]))
        self.assertNotIn("private", json.dumps(found))
        job.status = "done"
        hudpanels.publish_research(job)
        self.assertEqual(hudpanels.research()["status"], "done")
        self.assertIsNone(hudpanels.research(time.time() + 30))

    def test_only_timers_still_to_come_soonest_first(self):
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        rows = [{"label": "later", "ends": time.time() + 900, "at": False}, {"label": "gone", "ends": time.time() - 5},
                {"label": "tea", "ends": time.time() + 60, "at": False}]
        (config.DATA_DIR / "timers.json").write_text(json.dumps(rows), encoding="utf-8")
        self.assertEqual([r["label"] for r in hudpanels.reminders()], ["tea", "later"])

    def test_calm_is_a_setting_and_a_game_pauses_the_drawing(self):
        api = appwindow.Api()
        self.assertFalse(api.hud()["calm"])
        api.set_switch("calm", True)
        self.assertTrue(api.hud()["calm"])
        self.assertIn(["calm", "Calm motion", True], api.settings()["switches"])
        with mock.patch.object(hudpanels.gamemode, "active", lambda: True):
            self.assertTrue(api.hud()["paused"])

    def test_the_page_carries_its_own_fonts_and_research_is_deletable(self):
        html = appwindow.page()
        self.assertEqual(html.count("data:font/woff2;base64,"), 2)
        self.assertNotIn("/*FONTS*/", html)
        self.assertIn("function makeReactor", html)
        self.assertNotIn("Segoe UI Variable',Segoe UI,sans-serif;letter-spacing:.6em", html)
        hudpanels.publish_research(jobs.Job("x", False, 1))
        covered = [p for s in privacy.stores() for p in privacy._found(s[3])]
        self.assertIn(config.DATA_DIR / "hud-research.json", covered)


if __name__ == "__main__":
    unittest.main()
