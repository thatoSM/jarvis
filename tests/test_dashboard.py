"""System dashboard: every PC call goes through a fake Host, so nothing here touches the real machine
(except the clearly marked RealHost tests, which only read this computer and use temp folders).
Named to sort after test_commands (it imports jarvis.tools, which needs the fake Gemini SDK installed there)."""
import json
import os
import pathlib
import tempfile
import time
import unittest
from unittest import mock

try:
    import test_commands  # noqa: F401
except ImportError:
    from tests import test_commands  # noqa: F401

from jarvis import windowcmd, config, confirm, intent, main  # noqa: E402
from jarvis.dashboard import actions, checks, host as hostmod, probes, scanner  # noqa: E402
from jarvis.tool_schema import to_ollama_tool  # noqa: E402
from jarvis.tools import ALL_TOOLS, DESTRUCTIVE, system as system_tools  # noqa: E402

GB = 1024 ** 3
MB = 1024 ** 2


class FakeHost:
    """A made-up PC with deliberately odd names: if any name were hard-coded in the dashboard, these would not show up."""
    windows = True

    def __init__(self):
        self.t = 1_000_000.0
        self.asked_to_close, self.deleted, self.startup_set, self.opened, self.http_posts = [], [], [], [], []
        self.temp = pathlib.Path(tempfile.gettempdir()) / "fakepc-temp"
        self.temp_files = [(str(self.temp / "a.tmp"), 40 * MB), (str(self.temp / "sub" / "b.tmp"), 10 * MB),
                           (str(self.temp.parent / "NOT-IN-TEMP.txt"), 5 * MB)]
        self.net_up, self.ollama_up, self.hot = True, True, 62.0
        self.ram_used_percent = 55.0
        self.disk_free = 100 * GB
        self.fail = set()
        self.procs = [{"name": "zorblax.exe", "pid": 11, "rss": 900 * MB, "mine": True},
                      {"name": "zorblax.exe", "pid": 12, "rss": 300 * MB, "mine": True},
                      {"name": "svchost.exe", "pid": 4, "rss": 700 * MB, "mine": True},
                      {"name": "systemthing.exe", "pid": 5, "rss": 600 * MB, "mine": False},
                      {"name": "python.exe", "pid": 6, "rss": 50 * MB, "mine": True}]
        self.startup = [{"name": "QuuxSync", "command": "C:\\q.exe", "scope": "user", "source": "HKCU Run", "enabled": True},
                        {"name": "WidgetHelper", "command": "C:\\w.exe", "scope": "machine", "source": "HKLM Run", "enabled": True}]

    def now(self):
        return self.t

    def _maybe_fail(self, name):
        if name in self.fail:
            raise OSError(f"{name} is broken")

    def which(self, name):
        return {"nvidia-smi": "x", "wsl": "x", "git": "x"}.get(name)

    def run(self, args, timeout=8, encoding="utf-8"):
        if args[0] == "nvidia-smi":
            return 0, f"Fake Card 9000, {self.hot}, 2100, 6144, 31\n"
        if args[0] == "wsl.exe":
            return 0, "  NAME      STATE           VERSION\n* Ubuntu-24.04    Running         2\n  Debian    Stopped         2\n"
        if args[0] == "git":
            return 0, "git version 2.50.0"
        if args[0] == "netsh":
            return 0, "    SSID                   : HomeNet\n    Signal                 : 81%\n"
        return 127, ""

    def tcp(self, host, port, timeout=1.5):
        return self.net_up

    def http_json(self, url, timeout=2.0, data=None):
        if data is not None:
            self.http_posts.append((url, data))
            return {}
        if not self.ollama_up or "8085" in url:
            return None
        if url.endswith("/api/tags"):
            return {"models": [{"name": "tiny-model:1b"}, {"name": "llama3.2:3b"}]}
        if url.endswith("/api/ps"):
            return {"models": [{"name": "llama3.2:3b", "size_vram": 2_200 * MB}]}
        return None

    def memory(self):
        self._maybe_fail("memory")
        return {"total": 16 * GB, "used": int(16 * GB * self.ram_used_percent / 100), "percent": self.ram_used_percent, "swap_used": 0, "swap_total": 0}

    def cpu(self):
        return {"cores": 6, "threads": 12, "percent": 12.0}

    def disks(self):
        return [{"mount": "Q:\\", "fstype": "NTFS", "total": 500 * GB, "free": self.disk_free},
                {"mount": "R:\\", "fstype": "NTFS", "total": 1000 * GB, "free": 600 * GB},
                {"mount": "/tiny", "fstype": "squashfs", "total": 10 * MB, "free": 0}]

    def processes(self):
        return self.procs

    def windows_of(self, name):
        return [] if name in getattr(self, "windowless", ()) else [name]  # a "handle" per program with a window

    def terminate_named(self, name):
        self.asked_to_close.append(name)
        return 2

    def interfaces(self):
        return [{"name": "Wi-Fi", "ip": "192.168.1.20", "speed_mbps": 300}]

    def sensors(self):
        return {}

    def uninstall_entries(self):
        return [{"name": "Zorblax Studio", "version": "3.1", "publisher": "Nobody", "size_kb": 1},
                {"name": "Alpha Tool", "version": "1.0", "publisher": "X", "size_kb": 1}]

    def startup_entries(self):
        return self.startup

    def set_startup_enabled(self, entry, enabled):
        self.startup_set.append((entry["name"], enabled))
        entry["enabled"] = enabled

    def logon_tasks(self):
        return ["Jarvis autostart", "SomeUpdater"]

    def services(self):
        return [{"name": "FooSvc", "display": "Foo Service", "status": "running", "start": "automatic"},
                {"name": "BarSvc", "display": "Bar Service", "status": "stopped", "start": "automatic"},
                {"name": "BazSvc", "display": "Baz Service", "status": "stopped", "start": "manual"}]

    def find_git_repos(self, roots, **kw):
        return ["C:/work/projectone", "C:/work/project-two"]

    def git(self, repo, *args):
        if args[0] == "status":
            if repo.endswith("projectone"):
                return 0, "# branch.oid abc\n# branch.head main\n# branch.upstream origin/main\n# branch.ab +2 -1\n1 .M N... 100644 100644 100644 a b file.py\n? new.txt\n"
            return 0, "# branch.oid abc\n# branch.head feature\n"
        return 0, str(int(self.t) - 86400)

    def temp_dir(self):
        return self.temp

    def old_files(self, folder, days, budget_seconds=10):
        return list(self.temp_files)

    def delete_file(self, path):
        self.deleted.append(path)
        return True

    def open_folder(self, path):
        self.opened.append(path)


def scan_with(host, **kw):
    return scanner.scan(host=host, roots=["C:/work"], ollama_url="http://ollama.test", ollama_model="llama3.2:3b", **kw)


class ScanTests(unittest.TestCase):
    def test_everything_is_discovered_from_the_pc_not_hard_coded(self):
        snap = scan_with(FakeHost())
        self.assertEqual(snap["errors"], {})
        d = snap["data"]
        self.assertEqual({a["name"] for a in d["apps"]["items"]}, {"Zorblax Studio", "Alpha Tool"})
        self.assertEqual(d["services"]["running"], 1)
        self.assertEqual(d["services"]["auto_stopped"], ["BarSvc"])
        self.assertEqual([e["name"] for e in d["startup"]["items"]], ["QuuxSync", "WidgetHelper"])
        self.assertEqual([x["mount"] for x in d["disks"]["items"]], ["Q:\\", "R:\\"])  # the 10 MB squashfs is not a drive
        self.assertEqual(d["memory"]["top"][0]["name"], "zorblax.exe")
        self.assertEqual(d["memory"]["top"][0]["rss"], 1200 * MB)  # both zorblax processes added up
        self.assertEqual(d["gpu"]["gpus"][0]["temp_c"], 62.0)
        self.assertEqual(d["network"]["wifi"], {"ssid": "HomeNet", "signal": "81%"})
        self.assertEqual(d["tools"]["ollama"]["loaded"], [{"name": "llama3.2:3b", "vram_mb": 2200}])
        self.assertEqual(d["tools"]["wsl"]["distros"][0], {"name": "Ubuntu-24.04", "state": "Running", "version": "2"})
        names = {r["name"]: r for r in d["repos"]["items"]}
        self.assertEqual((names["projectone"]["ahead"], names["projectone"]["behind"], names["projectone"]["dirty"]), (2, 1, 2))
        self.assertEqual(names["project-two"]["branch"], "feature")
        self.assertFalse(names["project-two"]["has_upstream"])

    def test_one_broken_probe_does_not_hide_the_others(self):
        host = FakeHost()
        host.fail = {"memory"}
        snap = scan_with(host)
        self.assertIn("memory", snap["errors"])
        self.assertIn("disks", snap["data"])
        self.assertNotIn("memory", snap["data"])
        self.assertIn("could not read the memory", " ".join(m for _, m in checks.health(snap)))
        self.assertIn("could not read memory", checks.details(snap, "memory"))

    def test_cpu_temperature_is_honest_when_windows_gives_none(self):
        snap = scan_with(FakeHost())
        t = snap["data"]["temperatures"]
        self.assertFalse(t["available"])
        self.assertIn("LibreHardwareMonitor", t["reason"])
        self.assertIn("unavailable", checks.details(snap, "temperatures"))

    def test_cpu_temperature_from_libre_hardware_monitor_when_it_runs(self):
        host = FakeHost()
        tree = {"Text": "Sensor", "Children": [{"Text": "Ryzen 5 3600", "Children": [{"Text": "Temperatures", "Children": [
            {"Text": "CPU Package", "Value": "54.5 °C", "Children": []}, {"Text": "Core #1", "Value": "51,0 °C", "Children": []}]}]}]}
        real = host.http_json
        host.http_json = lambda url, timeout=2.0, data=None: tree if "8085" in url else real(url, timeout, data)
        t = probes.temperatures(host)
        self.assertTrue(t["available"])
        self.assertEqual(t["cpu_c"], 54.5)
        self.assertIn("give or take", checks.details({"data": {"temperatures": t}, "errors": {}, "taken_at": time.time()}, "temperatures"))

    def test_no_nvidia_card_is_not_an_error(self):
        host = FakeHost()
        host.which = lambda name: None
        snap = scan_with(host)
        self.assertFalse(snap["data"]["gpu"]["available"])
        self.assertEqual(snap["errors"], {})

    def test_cache_reuses_a_fresh_scan_and_refreshes_on_request_or_age(self):
        now, calls = [1000.0], []
        cache = scanner.Cache(scan_fn=lambda: calls.append(1) or {"taken_at": now[0], "data": {}, "errors": {}}, clock=lambda: now[0], persist=False)
        cache.get()
        cache.get()
        self.assertEqual(len(calls), 1)
        cache.get(refresh=True)
        now[0] += scanner.FRESH_SECONDS + 1
        cache.get()
        self.assertEqual(len(calls), 3)

    def test_snapshot_round_trips_through_json_with_its_age(self):
        snap = scan_with(FakeHost())
        path = pathlib.Path(tempfile.mkdtemp()) / "d.json"
        scanner.save(snap, path)
        self.assertEqual(scanner.load(path)["taken_at"], snap["taken_at"])
        self.assertEqual(scanner.age_text(snap, now=snap["taken_at"] + 5), "just now")
        self.assertEqual(scanner.age_text(snap, now=snap["taken_at"] + 600), "10 minutes ago")


class HealthTests(unittest.TestCase):
    def levels(self, host):
        return checks.health(scan_with(host))

    def test_a_healthy_pc_says_so(self):
        text = checks.spoken_summary(scan_with(FakeHost()))
        self.assertIn("Everything looks healthy", text)
        self.assertIn("Memory is 55 percent used", text)

    def test_each_problem_is_reported(self):
        host = FakeHost()
        host.disk_free, host.hot, host.ram_used_percent, host.net_up, host.ollama_up = 12 * GB, 83.0, 91.0, False, False
        text = " | ".join(m for _, m in self.levels(host))
        self.assertIn("drive Q: is getting full, 12 gigabytes free", text)
        self.assertIn("graphics card is hot at 83 degrees", text)
        self.assertIn("memory is 91 percent used", text)
        self.assertIn("no internet", text)
        self.assertIn("Ollama is not running", text)

    def test_gpu_threshold_is_80_degrees(self):
        host = FakeHost()
        host.hot = 79.0
        self.assertFalse([m for _, m in self.levels(host) if "graphics card" in m])
        host.hot = 80.0
        self.assertTrue([m for _, m in self.levels(host) if "graphics card" in m])

    def test_almost_full_disk_is_the_worst_level_and_sorted_first(self):
        host = FakeHost()
        host.disk_free, host.ram_used_percent = 3 * GB, 90.0
        levels = self.levels(host)
        self.assertEqual(levels[0][0], "bad")

    def test_spoken_summary_stays_short(self):
        host = FakeHost()
        host.disk_free, host.hot, host.ram_used_percent, host.net_up, host.ollama_up = 2 * GB, 90.0, 97.0, False, False
        text = checks.spoken_summary(scan_with(host))
        self.assertLessEqual(len(text.split()), 110)
        self.assertIn("Plus", text)  # more than three problems: three are read, the rest counted

    def test_summary_still_works_when_every_probe_failed(self):
        text = checks.spoken_summary({"taken_at": time.time(), "data": {}, "errors": {"memory": "x"}})
        self.assertIn("Quick system check", text)


class UrgentTests(unittest.TestCase):
    def urgent(self, host, **kw):
        return checks.urgent(scan_with(host), **kw)

    def test_thresholds_are_10_gb_and_over_80_degrees(self):
        host = FakeHost()
        host.disk_free, host.hot = 10 * GB, 80.0
        self.assertEqual(self.urgent(host), [])
        host.disk_free, host.hot = 9.5 * GB, 81.0
        self.assertEqual(len(self.urgent(host)), 2)

    def test_a_watched_windows_service_that_is_down_is_urgent(self):
        host = FakeHost()
        self.assertIn("the BarSvc service is down", self.urgent(host, watch_services=["barsvc"]))
        self.assertEqual(self.urgent(host, watch_services=["FooSvc", "no-such-service"]), [])  # running or unknown: silent
        self.assertEqual(self.urgent(host), [])  # nothing is watched by default

    def test_summary_is_none_when_nothing_is_urgent_and_short_when_it_is(self):
        host = FakeHost()
        self.assertIsNone(checks.urgent_summary(scan_with(host)))
        host.disk_free, host.hot, host.ollama_up = 1 * GB, 95.0, False
        text = checks.urgent_summary(scan_with(host))
        self.assertTrue(text.startswith("Heads up"))
        self.assertIn("system status", text)


class QuietToolTests(unittest.TestCase):
    """The small model on this PC must not volunteer PC news: its report tools only answer when the words are about the PC."""
    def tearDown(self):
        intent.set_user_text(None)
        intent.set_local(False)

    def test_googles_models_are_never_refused_by_a_word_list(self):  # 25 Dec 11:43:44
        from jarvis.tools import system as tools
        intent.set_user_text("You said you'd keep an eye on the red client when League of Legends launches")
        answer = tools.system_details("apps", "Riot")
        self.assertNotEqual(answer, intent.NOT_ASKED)
        self.assertTrue(answer.startswith(intent.QUIET_NOTE))
        self.assertNotIn(intent.QUIET_NOTE, answer.say)  # the note is for the model, never read out

    def test_other_questions_get_a_refusal_not_the_report(self):
        intent.set_local(True)
        from jarvis.tools import system as tools
        for text in ["what time is it", "tell me a joke", "who wrote Dune", "open notepad", "remind me about milk"]:
            intent.set_user_text(text)
            self.assertEqual(tools.system_check(), intent.NOT_ASKED, text)
            self.assertEqual(tools.system_details("disks"), intent.NOT_ASKED, text)

    def test_questions_about_the_pc_are_answered(self):
        for text in ["system status", "how is my computer doing", "how much disk space is left", "is my GPU hot",
                     "which programs start with windows", "any unpushed projects"]:
            intent.set_user_text(text)
            self.assertTrue(intent.asked_about_pc(), text)

    def test_the_prompt_forbids_volunteering_it(self):
        self.assertIn("Never bring up the computer's health", config.SYSTEM_PROMPT)


class DetailsTests(unittest.TestCase):
    def setUp(self):
        self.snap = scan_with(FakeHost())

    def test_topics_and_filters(self):
        self.assertIn("Zorblax Studio 3.1", checks.details(self.snap, "apps", "zorb"))
        self.assertNotIn("Alpha", checks.details(self.snap, "apps", "zorb"))
        self.assertIn("QuuxSync (on, user)", checks.details(self.snap, "startup"))
        self.assertIn("Jarvis autostart", checks.details(self.snap, "startup"))
        self.assertIn("Drive Q:\\ has 100 of 500 gigabytes free", checks.details(self.snap, "disks"))
        self.assertIn("zorblax.exe 1200 MB x2", checks.details(self.snap, "memory"))
        self.assertIn("projectone on main, 2 changed files, 2 unpushed, 1 behind", checks.details(self.snap, "repos"))
        self.assertIn("Ubuntu-24.04 Running v2", checks.details(self.snap, "wsl"))
        self.assertIn("using 2200 MB of video memory", checks.details(self.snap, "ollama"))
        self.assertIn("accurate to about 1 to 2 degrees", checks.details(self.snap, "graphics"))
        self.assertIn("NOT reachable", checks.details(scan_with(self._offline()), "network"))
        self.assertIn("Topics I can report", checks.details(self.snap, "bananas"))

    def _offline(self):
        host = FakeHost()
        host.net_up = False
        return host

    def test_every_answer_says_how_old_it_is(self):
        for topic in ("apps", "disks", "memory", "gpu", "network", "tools", "repos", "startup", "services", "health"):
            self.assertIn("scanned", checks.details(self.snap, topic), topic)

    def test_long_lists_are_cut_with_a_count(self):
        host = FakeHost()
        host.uninstall_entries = lambda: [{"name": f"App {i:02d}", "version": "1", "publisher": "", "size_kb": 0} for i in range(40)]
        text = checks.details(scan_with(host), "apps")
        self.assertIn("28 more apps", text)


class ToolTests(unittest.TestCase):
    """The model-facing tools, with a fake PC and a scripted yes/no."""

    def setUp(self):
        self.host = FakeHost()
        self.cache = scanner.Cache(scan_fn=lambda: scan_with(self.host), clock=self.host.now, persist=False)
        self.patches = [mock.patch.object(actions, "CACHE", self.cache), mock.patch.object(system_tools, "CACHE", self.cache),
                        mock.patch.object(system_tools, "HOST", self.host)]
        for p in self.patches:
            p.start()
            self.addCleanup(p.stop)
        self.questions, self.answer = [], True
        confirm.set_confirmer(lambda q: self.questions.append(q) or self.answer)
        confirm.begin_turn()
        self.addCleanup(confirm.end_turn)

    def act(self, action, target=""):
        return system_tools.system_action(action, target)

    def test_tools_are_registered_and_the_action_tool_is_guarded(self):
        names = [f.__name__ for f in ALL_TOOLS]
        for n in ("system_check", "system_details", "system_action"):
            self.assertIn(n, names)
        self.assertEqual([n for n in DESTRUCTIVE if n.startswith("system")], ["system_action"])
        schema = to_ollama_tool(system_tools.system_action)["function"]
        self.assertEqual(schema["parameters"]["required"], ["action"])
        self.assertIn("close_program", schema["description"])

    def test_read_only_tools_never_ask(self):
        self.assertIn("Quick system check", system_tools.system_check())
        self.assertIn("Zorblax", system_tools.system_details("apps", "zorb"))
        self.assertEqual(self.questions, [])

    def test_unknown_action_is_refused_without_a_question_and_lists_the_allowed_ones(self):
        out = self.act("format_disk", "C:")
        self.assertIn("I can only do these", out)
        self.assertIn("close_program", out)
        self.assertEqual(self.questions, [])

    def test_close_program_asks_first_and_only_closes_on_yes(self):
        self.answer = False
        self.assertIn("said no", self.act("close_program", "zorblax.exe"))
        self.assertEqual(self.host.asked_to_close, [])
        self.assertIn("Close zorblax?", self.questions[0])
        confirm.begin_turn()
        self.answer = True
        with mock.patch.object(windowcmd, "shut", lambda handle: True) as _:
            self.assertIn("Closed zorblax", self.act("close_program", "zorblax"))  # ".exe" optional
        self.assertEqual(self.host.asked_to_close, [])  # windows were closed; no process was ended

    def test_close_never_ends_a_background_service(self):  # 25 Dec 11:43:52, RiotClientServices.exe
        self.host.windowless = ("zorblax.exe",)
        shut = []
        with mock.patch.object(windowcmd, "shut", lambda handle: shut.append(handle) or True):
            out = self.act("close_program", "zorblax")
        self.assertIn("background process", out)
        self.assertEqual((self.questions, shut, self.host.asked_to_close), ([], [], []))

    def test_a_services_name_closes_the_apps_window_instead(self):
        self.host.windowless = ("zorblax.exe",)
        shut = []
        with mock.patch.object(windowcmd, "find", lambda words: (7, "Zorblax") if words == "zorblax" else None), \
                mock.patch.object(windowcmd, "shut", lambda handle: shut.append(handle) or True):
            self.assertIn("Closed zorblax", self.act("close_program", "zorblax"))
        self.assertEqual((shut, self.host.asked_to_close), ([7], []))

    def test_stop_program_ends_the_processes_after_a_yes(self):
        self.answer = True
        self.assertIn("Asked 2 zorblax.exe", self.act("stop_program", "zorblax"))
        self.assertIn("Stop zorblax completely", self.questions[0])
        self.assertEqual(self.host.asked_to_close, ["zorblax.exe"])

    def test_close_program_refuses_protected_foreign_and_unknown_programs_without_asking(self):
        for name, word in (("svchost.exe", "protected"), ("systemthing.exe", "not running under your account"),
                           ("notepad.exe", "not one of the biggest")):
            self.assertIn(word, self.act("close_program", name))
        self.assertEqual((self.questions, self.host.asked_to_close), ([], []))

    def test_unload_ollama_models(self):
        self.assertIn("Unloaded llama3.2:3b", self.act("unload_ollama_models"))
        self.assertEqual(self.host.http_posts[0][1], {"model": "llama3.2:3b", "keep_alive": 0})
        self.assertIn("2200 MB video memory", self.questions[0])

    def test_unload_with_nothing_loaded_is_refused_without_asking(self):
        self.host.ollama_up = False
        self.cache.get(refresh=True)
        self.assertIn("No Ollama model", self.act("unload_ollama_models"))
        self.assertEqual(self.questions, [])

    def test_clean_temp_files_only_deletes_inside_the_temp_folder(self):
        out = self.act("clean_temp_files", "7")
        self.assertIn("Deleted 2 old temp files", out)
        self.assertEqual(len(self.host.deleted), 2)
        self.assertTrue(all(str(self.host.temp) in p for p in self.host.deleted))
        self.assertIn("Delete 3 files (55 megabytes)", self.questions[0])  # the question counts what the scan found
        self.assertIn("older than 7 days", self.questions[0])

    def test_clean_temp_days_are_clamped(self):
        seen = []
        self.host.old_files = lambda folder, days, budget_seconds=10: seen.append(days) or list(self.host.temp_files)
        self.act("clean_temp_files", "0")
        confirm.begin_turn()
        self.act("clean_temp_files", "99999")
        self.assertEqual(seen[0], 1)
        self.assertEqual(max(seen), 365)

    def test_startup_items_only_the_users_own_and_only_discovered_ones(self):
        self.assertIn("no longer start with Windows", self.act("disable_startup_item", "quuxsync"))
        self.assertEqual(self.host.startup_set, [("QuuxSync", False)])
        for target, word in (("WidgetHelper", "administrator"), ("Nonexistent", "did not find")):
            self.assertIn(word, self.act("disable_startup_item", target))
        self.assertIn("already off", self.act("disable_startup_item", "QuuxSync"))
        self.assertEqual(len(self.questions), 1)  # only the first one reached a question
        confirm.begin_turn()
        self.assertIn("now start with Windows", self.act("enable_startup_item", "QuuxSync"))

    def test_open_folder_knows_projects_and_drives_only(self):
        self.assertIn("Opened projectone", self.act("open_folder", "projectone"))
        self.assertEqual(self.host.opened, ["C:/work/projectone"])
        confirm.begin_turn()
        self.assertIn("Opened Q:", self.act("open_folder", "Q:"))
        confirm.begin_turn()
        self.assertIn("do not know", self.act("open_folder", "C:\\Windows\\System32"))

    def test_no_confirmer_or_no_utterance_means_no_action_at_all(self):
        confirm.end_turn()  # no utterance is open: nobody asked for anything
        self.assertIn("could not ask", self.act("close_program", "zorblax.exe"))
        self.assertEqual(self.host.asked_to_close, [])

    def test_the_source_never_uses_a_shell_or_a_model_supplied_command(self):
        root = pathlib.Path(hostmod.__file__).parent
        for path in list(root.glob("*.py")) + [root.parent / "tools" / "system.py"]:
            text = path.read_text(encoding="utf-8")
            self.assertNotIn("shell=True", text, path.name)
            self.assertNotIn("os.system", text, path.name)


class StartupSummaryTests(unittest.TestCase):
    def setUp(self):
        from jarvis.dashboard import announced
        self.announced = announced
        patch = mock.patch.object(announced, "PATH", pathlib.Path(tempfile.mkdtemp()) / "a.json")
        patch.start()
        self.addCleanup(patch.stop)

    def run_announce(self, host):
        speaker, done = mock.Mock(), mock.Mock()
        done.result.return_value = scan_with(host)
        with mock.patch("builtins.print") as shown:
            main.announce_dashboard(done, speaker)
        return speaker, shown

    def test_a_healthy_pc_is_silent_at_startup(self):
        speaker, shown = self.run_announce(FakeHost())
        speaker.speak.assert_not_called()
        self.assertTrue(any("nothing urgent" in str(c) for c in shown.call_args_list))

    def test_ordinary_warnings_are_not_spoken_at_startup(self):
        host = FakeHost()
        host.disk_free, host.ram_used_percent, host.net_up = 12 * GB, 91.0, False  # all "system status" news, none urgent
        speaker, _ = self.run_announce(host)
        speaker.speak.assert_not_called()

    def test_urgent_news_is_spoken_once_and_printed(self):
        host = FakeHost()
        host.disk_free, host.hot, host.ollama_up = 4 * GB, 85.0, False
        speaker, shown = self.run_announce(host)
        spoken = speaker.speak.call_args[0][0]
        self.assertIn("gigabytes free", spoken)
        self.assertIn("85 degrees", spoken)
        self.assertIn("Ollama is not running", spoken)
        self.assertNotIn("Memory", spoken)
        speaker.wait.assert_called_once()
        self.assertTrue(any("Heads up" in str(c) for c in shown.call_args_list))

    def test_a_restart_does_not_repeat_the_same_news(self):
        host = FakeHost()
        host.hot = 85.0
        first, _ = self.run_announce(host)
        second, _ = self.run_announce(host)
        first.speak.assert_called_once()
        second.speak.assert_not_called()
        host.hot = 90.0  # different news is spoken
        third, _ = self.run_announce(host)
        third.speak.assert_called_once()

    def test_the_startup_summary_can_be_turned_off(self):
        host = FakeHost()
        host.hot = 90.0
        with mock.patch.object(main.config, "DASHBOARD_STARTUP", "off"):
            speaker, _ = self.run_announce(host)
        speaker.speak.assert_not_called()

    def test_a_slow_or_broken_scan_is_one_printed_line_and_never_stops_jarvis(self):
        speaker = mock.Mock()
        slow = mock.Mock()
        slow.result.side_effect = TimeoutError()
        with mock.patch("builtins.print") as shown:
            main.announce_dashboard(slow, speaker)
            main.announce_dashboard(None, speaker)
        speaker.speak.assert_not_called()
        self.assertTrue(any("System check skipped" in str(c) for c in shown.call_args_list))

    def test_dashboard_is_a_known_flag_and_scan_starts_in_the_background(self):
        self.assertIn("--dashboard", main.KNOWN_FLAGS)
        with mock.patch("jarvis.dashboard.CACHE") as cache:
            cache.get.return_value = "snap"
            future = main.start_dashboard_scan()
            self.assertEqual(future.result(timeout=5), "snap")


class RealHostTests(unittest.TestCase):
    """The real Host, read-only against this machine and temp folders. Works on Linux and Windows."""

    def test_real_scan_runs_and_finds_core_facts(self):
        snap = scanner.scan(host=hostmod.Host(), roots=[], ollama_url="http://127.0.0.1:9", ollama_model="x")
        for key in ("disks", "memory", "network", "tools"):
            self.assertIn(key, snap["data"], snap["errors"])
        self.assertGreater(snap["data"]["memory"]["total"], 0)
        self.assertTrue(snap["data"]["disks"]["items"])
        self.assertFalse(snap["data"]["tools"]["ollama"]["running"])
        json.dumps(snap)  # must be saveable

    def test_find_old_delete_and_repo_discovery(self):
        h = hostmod.Host()
        base = pathlib.Path(tempfile.mkdtemp())
        old, new = base / "old.txt", base / "new.txt"
        old.write_text("x" * 10)
        new.write_text("y")
        past = time.time() - 30 * 86400
        os.utime(old, (past, past))
        found = h.old_files(base, 7)
        self.assertEqual([pathlib.Path(p).name for p, _ in found], ["old.txt"])
        self.assertTrue(h.delete_file(str(old)))
        self.assertFalse(old.exists())
        self.assertFalse(h.delete_file(str(old)))  # already gone: skipped, no crash
        (base / "work" / "proj" / ".git").mkdir(parents=True)
        (base / "work" / "node_modules" / "dep" / ".git").mkdir(parents=True)
        self.assertEqual(h.find_git_repos([str(base)]), [str(base / "work" / "proj")])

    def test_run_never_raises(self):
        self.assertEqual(hostmod.Host().run(["definitely-not-a-program-xyz"]), (127, ""))


if __name__ == "__main__":
    unittest.main()
