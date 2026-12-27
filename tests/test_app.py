"""The Jarvis app: parts appear with use, readings are never invented, yes/no still guards, nothing opens a port."""
import json
import threading
import time
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import appdata, appwindow, config, confirm, features, localcmd


def clean():
    for name in ("app.json", "app-samples.csv", "features.json"):
        (config.DATA_DIR / name).unlink(missing_ok=True)


class App(unittest.TestCase):
    def setUp(self):
        clean()
        self.addCleanup(clean)
        before = confirm._confirmer
        self.addCleanup(confirm.set_confirmer, before)

    def wait(self, api, state="done"):
        for _ in range(200):
            if api.poll()["state"] == state:
                return api.poll()
            time.sleep(0.02)
        self.fail(f"never reached {state}: {api.poll()}")

    def test_rules_are_edited_on_the_page_with_the_same_checks_as_by_voice(self):
        from jarvis import rules
        rules._file().unlink(missing_ok=True)
        self.addCleanup(lambda: rules._file().unlink(missing_ok=True))
        features.set_on("rules", True)
        api = appwindow.Api()
        rule = {"name": "water", "app": "", "trigger": {"on": "timer", "seconds": 60}, "do": [{"do": "alert", "value": "drink"}]}
        self.assertEqual(api.save_rule("", rule)["problem"], "")
        bad = dict(rule, app="outlook", do=[{"do": "type", "value": "hi"}])
        self.assertIn("never", api.save_rule("water", bad)["problem"])
        self.assertIn("not complete", api.save_rule("water", {"name": "x"})["problem"])
        self.assertEqual(api.rules()["rules"][0]["do"], rule["do"])
        self.assertNotIn("gamemode", [s[0] for s in api.settings()["switches"]])
        self.assertEqual(api.delete_rule("water")["rules"], [])

    def test_parts_appear_with_use_and_stay(self):
        self.assertEqual(appdata.visible(), [])
        appdata.use("pc")
        appdata.use("pc")
        self.assertEqual(appdata.visible(), ["pc"])
        appdata.show_all(True)
        self.assertEqual(appdata.visible(), list(appdata.PARTS))

    def test_missing_readings_say_why(self):
        self.assertIn("not available", json.dumps(appdata.pc_info(inventory={})))
        self.assertEqual(appdata.gpu_read(run=lambda *a, **k: None), {})
        reading = appdata.live(gpu={}, board={})
        self.assertIsNone(reading["cpu_temp"])
        self.assertIn("LibreHardwareMonitor", reading["why_no_temp"])

    def test_gpu_line(self):
        card = appdata.gpu_read(run=lambda *a, **k: "GTX 1660 SUPER, 51, 12, 1900, 6144, [N/A], 560.1")
        self.assertEqual((card["temp"], card["fan"], card["memory_total"]), (51.0, None, 6144.0))

    def test_one_sample_a_minute_kept_seven_days(self):
        reading = {"cpu": 10.0, "cpu_temp": None, "gpu": {}}
        for at in (1000, 1010, 1070, 1070 + 8 * 86400):
            appdata.sample(at, reading)
        self.assertEqual([r[0] for r in appdata.samples(1070 + 8 * 86400)], [1070 + 8 * 86400])

    def test_ask_answers_and_records(self):
        class Brain:
            def ask(self, text):
                return "Lesotho's capital is Maseru."
        api = appwindow.Api(brain_factory=Brain)
        self.assertTrue(api.ask("what is the capital of Lesotho"))
        self.assertEqual(self.wait(api)["answer"], "Lesotho's capital is Maseru.")
        self.assertEqual(api.boot()["parts"], ["history", "storage"])  # Storage is always offered
        self.assertEqual(api.open_page("history")["data"][0]["heard"], "what is the capital of Lesotho")

    def test_a_destructive_tool_waits_for_your_click(self):
        class Brain:
            def ask(self, text):
                return "Deleted." if confirm.ask("Delete the note?") else "Kept."
        for click, said in ((True, "Deleted."), (False, "Kept.")):
            api = appwindow.Api(brain_factory=Brain)
            api.ask("delete my note")
            self.assertIn("Delete the note?", self.wait(api, "asking")["question"])
            api.confirm(click)
            self.assertEqual(self.wait(api)["answer"], said)

    def test_page_is_one_offline_file(self):
        html = appwindow.page()
        self.assertNotIn("/*THREE*/", html)
        for outside in ("https://fonts.", "cdnjs", "<script src=", 'id="demo"', "Sample content"):
            self.assertNotIn(outside, html)

    def test_voice_opens_it_only_when_switched_on(self):
        started = []
        features.set_on("app", False)
        with mock.patch.object(appwindow, "launch", lambda: started.append(1) or True):
            self.assertIsNone(features.try_local("open jarvis"))
            localcmd.try_local("turn on jarvis app")
            self.assertEqual(str(localcmd.try_local("open jarvis")), "Opening Jarvis.")
            localcmd.try_local("show the pc page")
        self.assertEqual((len(started), appdata.visible()), (2, ["pc"]))


if __name__ == "__main__":
    unittest.main()
