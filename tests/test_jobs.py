"""Background jobs, research reports and routines at a time of day. No internet, no model, no real clock."""
import threading
import time
import unittest
from datetime import datetime, timedelta
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)

from jarvis import claims, config, features, jobs, localcmd, pagetext, routines
from jarvis.tools import jobs_tool, timers

PAGE = "A long page about kettles. " * 30


class Base(unittest.TestCase):
    def setUp(self):
        self.said = []
        for target, name, value in ((timers, "_notify", self.said.append), (jobs, "_jobs", []), (jobs, "PAUSE", 0)):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.addCleanup(pagetext.forget)
        for path in (jobs._folder().glob("*.md") if jobs._folder().exists() else []):
            path.unlink()
        routines._file().unlink(missing_ok=True)

    def wait(self, check):
        end = time.time() + 5
        while not check() and time.time() < end:
            time.sleep(0.01)
        self.assertTrue(check())


class Research(Base):
    def web(self, reply):
        found = lambda q: [(f"Page {n}", "", f"https://site{n}.test/a") for n in range(1, 4)]
        for name, value in (("search", found), ("fetch", lambda url: PAGE), ("ask", reply)):
            patch = mock.patch.object(jobs, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_report_cites_only_sources_it_read_and_he_hears_one_line(self):
        self.web(lambda p: "kettle prices" if "queries" in p else "SHORT: Kettles are cheap.\n## Prices\nThey cost little [1][9].")
        out = jobs_tool.start_research("cheap kettles")
        self.assertIn("I'll tell you when", out)
        self.wait(lambda: self.said)
        self.assertEqual(self.said, ["Your research on cheap kettles is ready, from 3 sources. Kettles are cheap. Say 'read me the report' for more."])
        text = jobs.report("kettles").read_text(encoding="utf-8")
        self.assertIn("[1].", text)
        self.assertNotIn("[9]", text)
        self.assertIn("https://site3.test/a", text)
        self.assertIn("never orders", jobs_tool.research_report())
        self.assertTrue(pagetext.recent())

    def test_no_page_read_is_said_honestly(self):
        self.web(lambda p: "x y z query")
        with mock.patch.object(jobs, "fetch", lambda url: ""):
            jobs.start("kettles")
            self.wait(lambda: self.said)
        self.assertIn("found nothing that answers kettles", self.said[0])
        self.assertIn("Try", self.said[0])
        self.assertIsNone(jobs.report())

    def test_an_engines_leftover_link_is_not_a_result(self):
        def engine(name, query):
            return [("junk", "", "https://v1/next"), ("page", "", "https://example.com/geysers")]

        with mock.patch.object(config, "UNDER_TEST", False), mock.patch.object(jobs, "_engine", engine):
            self.assertEqual([url for _, _, url in jobs.search("geysers")], ["https://example.com/geysers"])

    def test_it_searches_again_until_the_pages_answer_and_reads_only_chosen_ones(self):
        searched, written = [], []

        def reply(p):
            if "Which of these" in p:
                return "2, 3"
            if "Answer only from" in p:
                written.append(p)
                return "NOTHING" if len(written) == 1 else "SHORT: Yes, they pay off.\nThey save power [1]."
            return "solar geyser cost" if "tried" not in p else f"solar geyser payback {len(searched)}"
        self.web(reply)
        hits = lambda q: searched.append(q) or [(f"Page {n}", "", f"https://s{len(searched)}-{n}.test/a") for n in range(1, 4)]
        with mock.patch.object(jobs, "search", hits):
            jobs.start("are solar geysers worth it")
            self.wait(lambda: self.said)
        self.assertIn("Yes, they pay off", self.said[0])
        self.assertGreater(len(searched), 1)
        self.assertNotIn("-1.test", jobs.report().read_text(encoding="utf-8"))

    def test_you_keep_talking_while_it_runs_and_can_stop_it(self):
        gate = threading.Event()
        self.web(lambda p: gate.wait(5) and "SHORT: done")
        for topic in ("one", "two", "three"):
            jobs.start(topic, deep=False)
        self.assertEqual([j.status for j in jobs.active()], ["running", "running", "waiting"])
        self.assertIn("one", jobs_tool.list_jobs())
        self.assertIn("two", jobs_tool.cancel_job("two"))
        self.assertEqual([j.topic for j in jobs.active()], ["one", "three"])
        gate.set()
        self.wait(lambda: not jobs.active() and len(self.said) == 2)
        self.assertFalse(any("two" in line for line in self.said))

    def test_a_restart_starts_the_cut_off_job_again(self):
        gate = threading.Event()
        self.web(lambda p: gate.wait(5) and "SHORT: done")
        first = jobs.start("solar panels")
        self.addCleanup(first.cancel.set)  # or its thread speaks into the next test
        jobs._jobs.clear()  # the program ended
        jobs.restore()
        self.assertIn("starting again on solar panels", self.said[0])
        self.assertEqual([j.topic for j in jobs.active()], ["solar panels"])
        jobs.cancel()
        first.cancel.set()
        gate.set()

    def test_a_quote_that_is_in_no_page_is_marked(self):
        pages = [("t", "u", "Kettles use two thousand watts of power.")]
        self.assertNotIn("not found", jobs._check_quotes('It says "use two thousand watts of power" [1].', pages))
        self.assertIn("not found", jobs._check_quotes('It says "kettles are the best thing ever made" [1].', pages))

    def test_private_addresses_are_never_read(self):
        for url in ("http://127.0.0.1:11434/api/tags", "http://192.168.0.1/", "http://localhost/", "file:///etc/passwd", "ftp://x.test/"):
            self.assertFalse(jobs._public(url), url)

    def test_the_promise_is_backed_only_when_a_job_started(self):
        line = "I'll tell you when it's done."
        self.assertFalse(claims._later(line, {"start_research"}))
        self.assertTrue(claims._later(line, set()))


class Routines(Base):
    def setUp(self):
        super().setUp()
        features.set_on("routines", True)
        self.addCleanup(features.set_on, "routines", False)

    def test_said_by_voice_with_a_time(self):
        out = localcmd.try_local("Every morning, open youtube and tell me the weather.")
        self.assertIn("every day at 07:00", out)
        saved = routines.load()["morning"]
        self.assertEqual(saved["steps"], ["open youtube", "tell me the weather"])
        self.assertIn("18:30", localcmd.try_local("every evening at 6:30 pm open gmail"))
        self.assertIsNone(features.try_local("every morning remind me to stretch"))  # a reminder is the model's set_timer

    def test_runs_once_at_its_time_opens_and_looks_up(self):
        routines.create("morning", "open youtube then tell me the weather", "07:00", "day")
        day = datetime.now().replace(hour=7, minute=1) + timedelta(days=1)
        done, looked = [], []
        with mock.patch.object(localcmd, "try_local", lambda s: done.append(s) or "Opening YouTube." if s.startswith("open") else None), \
                mock.patch.object(jobs, "start", lambda topic, **kw: looked.append(topic) or True):
            routines.run_due(day.replace(hour=6))
            routines.run_due(day)
            routines.run_due(day + timedelta(minutes=5))
        self.assertEqual((done, looked), (["open youtube"], ["tell me the weather"]))
        self.assertEqual(self.said, ["Your morning routine. Opening YouTube. I'm looking the rest up and will tell you."])

    def test_late_weekends_and_what_may_not_run_alone(self):
        entry = {"steps": ["open youtube"], "at": "07:00", "every": "weekday", "last": ""}
        monday = datetime(2026, 12, 28, 9, 0)
        self.assertTrue(routines._due(entry, monday))
        self.assertFalse(routines._due(entry, monday.replace(hour=13)))
        self.assertFalse(routines._due(entry, datetime(2026, 12, 27, 9, 0)))
        self.assertEqual(jobs_tool.create_routine("x", "delete my downloads", "07:00", "day").status, "refused")
        self.assertEqual(jobs_tool.create_routine("x", "open youtube", "soon").status, "asked")


if __name__ == "__main__":
    unittest.main()
