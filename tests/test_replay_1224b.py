"""Gate: the browser job and the conversation of 24 December, 16:29 to 16:34. Page contents are made up: the repository is public."""
import asyncio
import functools
import http.server
import json
import tempfile
import threading
import time
import unittest
import unittest.mock
from pathlib import Path
from types import SimpleNamespace as NS

import replay
from jarvis import config, confirm, conversation, live, pagetext, request, stopflag, turnlog
from jarvis import result as res
from jarvis.browser import agent, engine, proactive, tools
from jarvis.humantest import realcheck

ASKED = "On browser window, go to Wikipedia, search for GTX 1660 Super, and tell me what date it launched."

# a narrow window: the search box is folded away behind a "Search" button
FOLDED = """<title>GeForce 16 series - Some Encyclopedia</title><h1>GeForce 16 series</h1>
<button type=button onclick="document.getElementById('s').style.display='block'">Search</button>
<input id=s type=search aria-label="Search the encyclopedia" style="display:none">
<table><caption>Desktop cards</caption>
<tr><th rowspan=2>Model</th><th rowspan=2>Launch</th><th colspan=2>Memory</th></tr><tr><th>Size</th><th>Type</th></tr>
<tr><th>GeForce GTX 1660</th><td>March 14, 2019</td><td>6 GB</td><td>GDDR5</td></tr>
<tr><th>GeForce GTX 1660 Super</th><td>October 29, 2019<sup>[12]</sup></td><td>6 GB</td><td>GDDR6</td></tr></table>"""


def data_dir(test):
    folder = tempfile.TemporaryDirectory()
    test.addCleanup(folder.cleanup)
    patched(test, config, "DATA_DIR", Path(folder.name))
    return Path(folder.name)


def patched(test, target, name, value):
    patch = mock = unittest.mock.patch.object(target, name, value)
    patch.start()
    test.addCleanup(mock.stop)


class Page(unittest.TestCase):
    def setUp(self):
        folder = data_dir(self)
        (folder / "folded.html").write_text(FOLDED, encoding="utf-8")
        handler = functools.partial(http.server.SimpleHTTPRequestHandler, directory=str(folder))
        handler.func.log_message = lambda *a: None
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        patched(self, config, "BROWSER_HEADLESS", True)
        stopflag.clear()
        stopflag.begin_task()
        pagetext.forget()
        confirm.begin_turn("find the date on the page")
        self.addCleanup(confirm.end_turn)
        self.addCleanup(engine.shutdown)
        try:
            opened = tools.web_open(f"http://127.0.0.1:{server.server_port}/folded.html")
        except Exception as err:
            raise unittest.SkipTest(f"no browser here: {err}")
        if opened.status != "ok":
            raise unittest.SkipTest(f"no browser here: {opened}")

    def test_a_folded_search_box_is_opened_and_typed_into(self):
        value = tools.web_type("Search", "GTX 1660 Super")
        self.assertEqual(value.status, "ok", value)

    def test_find_gives_the_whole_row_with_its_column_headings(self):
        value = tools.web_find("GTX 1660 Super")
        self.assertIn("Model: GeForce GTX 1660 Super | Launch: October 29, 2019 | Memory / Size: 6 GB | Memory / Type: GDDR6", value)
        self.assertNotIn("March 14", value)


class OwnWindow(unittest.TestCase):
    def test_after_a_failed_step_no_other_browser_and_no_screen(self):
        req = request.Request(ASKED)
        req.record("web_type", {"field": "Search"}, res.failed("no box", "not_found"))
        for name in ("open_website", "pc_look", "pc_click", "pc_read_screen"):
            self.assertEqual(req.gave_up(name).reason, "own_window", name)
        self.assertIsNone(req.gave_up("web_type"))
        self.assertIsNone(req.gave_up("web_find"))

    def test_before_any_failure_they_are_allowed(self):
        req = request.Request(ASKED)
        req.record("web_open", {}, res.ok("opened", "x"))
        self.assertIsNone(req.gave_up("open_website"))

    def test_go_off_never_touches_the_pc(self):
        for said in ("go off", "Jarvis, switch off", "okay you can shut down now"):
            req = request.Request(said)
            for name in ("restart_jarvis", "system_action", "pc_press"):
                self.assertIsNotNone(req.gave_up(name), (said, name))
        for said in ("shut down the computer", "switch off the captions", "go off and find me a kettle"):
            self.assertFalse(request.dismissal(said), said)


class Agent(unittest.TestCase):
    def setUp(self):
        data_dir(self)
        stopflag.clear()
        stopflag.begin_task()
        agent._dead.clear()
        self.addCleanup(agent._dead.clear)
        confirm.begin_turn(ASKED)
        self.addCleanup(confirm.end_turn)
        patched(self, config, "AGENT_MODELS", ["slow", "next"])

    def test_the_question_goes_straight_to_web_task_as_a_short_lookup(self):
        self.assertTrue(agent.web_job(ASKED))
        self.assertTrue(agent.is_lookup(ASKED))
        for said in ("open YouTube and search cats", "what's the time", "go to Gmail and send the message"):
            self.assertFalse(agent.web_job(said), said)

    def test_a_slow_model_hands_over_and_the_next_carries_on_from_the_page(self):
        prompts = []

        def ask(task, model, state):
            prompts.append((model, task))
            if model == "slow":
                state.done.append("web_open")
                raise TimeoutError("timed out")
            return "DONE: October 29, 2019."

        patched(self, agent, "ask_model", ask)
        patched(self, agent, "_take_over", lambda task, state: task + " CARRY ON")
        ok, sentence, model, _steps = agent.work(ASKED, 25)
        self.assertEqual((model, prompts[1][1].endswith("CARRY ON")), ("next", True))
        self.assertIn("From memory", sentence)  # it opened no page itself, so it may not pass this off as read
        log = [json.loads(line) for line in agent.model_log_path().read_text(encoding="utf-8").splitlines()]
        self.assertTrue(log[0]["note"].startswith("too slow"))

    def test_out_of_time_is_said_plainly(self):
        patched(self, agent, "ask_model", lambda *a: self.fail("no time left: no model call"))
        ok, sentence, _model, _steps = agent.work(ASKED, -1)
        self.assertFalse(ok)
        self.assertIn("did not get it", sentence)


class Talk(unittest.TestCase):
    """The decisions are the model's; here it is scripted, so this shows what Jarvis DOES with each one. Whether the real
    model decides right is checked by run.ps1 -Mode realcheck."""

    def setUp(self):
        self.data = data_dir(self)
        self.r = replay.Replay(self)

    def turn(self, words, control=None):
        self.r.hears(words)
        if control:
            self.r.s._control(self.r.c, control, lambda *_: None)
        self.r.s._finish_turn(self.r.c, lambda *_: None)

    def test_twenty_endings_end_and_twenty_lookalikes_do_not(self):
        self.assertGreaterEqual(min(len(realcheck.ENDINGS), len(realcheck.LOOKALIKES)), 20)
        for words in realcheck.ENDINGS:
            self.turn(words, {"action": "end"})
            self.assertTrue(self.r.c.ending, words)
            self.r.c.ending = False
        for words in realcheck.LOOKALIKES:
            self.turn(words)
            self.assertFalse(self.r.c.ending, words)  # no phrase list closes the line any more
        log = [json.loads(line) for line in (self.data / "conversation-decisions.jsonl").read_text(encoding="utf-8").splitlines()]
        self.assertEqual([x["decision"] for x in log], ["end"] * len(realcheck.ENDINGS) + ["keep talking"] * len(realcheck.LOOKALIKES))

    def test_the_next_words_after_the_goodbye_carry_on(self):
        self.turn("we're good", {"action": "end"})
        self.r.hears("oh and one more thing")
        self.assertFalse(self.r.c.ending)

    def test_hold_and_stay_set_the_listening_time(self):
        for name, value in (("FOLLOWUP_SECONDS", config.FOLLOWUP_DEFAULT), ("LIVE_FOLLOWUP_SECONDS", 30.0)):  # other tests shorten these
            patch = unittest.mock.patch.object(config, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.turn("wait a sec", {"action": "hold"})
        self.assertEqual(self.r.s._window(self.r.c), 60)
        self.turn("okay", {"action": "stay", "seconds": 8})
        self.assertEqual(self.r.s._window(self.r.c), 30)  # never shorter than your own setting (25 Dec, 19:42)

    def test_a_new_request_drops_the_running_job_and_a_side_remark_does_not(self):
        for words, drops in (("summarize this", True), ("open YouTube", True), ("how long will it take?", False), ("thanks", False),
                             ("go off", False)):
            job = live._Job(request.Request(ASKED), ASKED, self.r.t)
            self.r.c.job, self.r.c.user_text, self.r.c.last_user_text_at = job, words, self.r.t + 5
            self.r.s._replace_job(self.r.c, lambda *_: None)
            self.assertEqual(job.cancel.is_set(), drops, words)
        stopflag.begin_task()

    def test_the_same_line_is_never_said_twice(self):
        req = self.r.c.request = request.Request(ASKED)
        req.spoken.append("It launched on October 29, 2019.")
        self.r.s._have_said(self.r.c, "It launched on October 29, 2019.")
        self.assertIsNone(self.r.c.truth)


class JobsInLive(unittest.TestCase):
    def setUp(self):
        data_dir(self)
        stopflag.clear()
        stopflag.begin_task()
        self.r = replay.Replay(self)
        patched(self, config, "AGENT_LOOKUP_SECONDS", 1.0)
        self.r.c.user_text = ASKED

    def job(self, run):
        def web_task(task: str):
            self.r.ran.append(("web_task", task))
            return run()
        self.r.tool(web_task)

    def lookup(self, run):
        def web_lookup(site: str, search: str = "", question: str = ""):
            self.r.ran.append(("web_lookup", site, search))
            return run()
        self.r.tool(web_lookup)

    def test_a_single_tool_call_for_the_question_runs_one_lookup(self):
        self.lookup(lambda: res.ok("Launch: October 29, 2019.", "read the page", say="October 29, 2019."))
        for tool, args in (("web_open", {"address": "https://en.wikipedia.org"}), ("web_task", {"task": ASKED})):
            self.r.ran.clear()
            self.r.c.request = None
            out = self.r.calls(tool, **args)
            self.assertEqual(self.r.ran, [("web_lookup", "en.wikipedia.org", "GTX 1660 Super")], tool)
            self.assertIn("October 29", out)

    def test_a_job_that_needs_clicking_still_goes_to_web_task(self):
        self.r.c.user_text = "go to wikipedia, click through to the history page and tell me when it started"
        self.job(lambda: res.ok("Done.", "checked"))
        self.r.calls("web_open", address="https://en.wikipedia.org")
        self.assertEqual(self.r.ran[0][0], "web_task")

    def test_a_lookup_that_runs_over_is_answered_with_words_not_silence(self):
        clock = lambda: time.monotonic()
        self.r.s.clock = clock
        self.lookup(lambda: time.sleep(6) or res.ok("late", "read the page"))
        out = self.r.calls("web_lookup", site="wikipedia", search="x")
        self.assertEqual((out.status, out.reason), ("unconfirmed", "timeout"))
        self.assertIn("too long", self.r.c.request.outcome())
        self.assertIsNotNone(self.r.c.answer_due)


class Extras(unittest.TestCase):
    def test_no_offer_during_a_task_or_just_after(self):
        offers = proactive.Offers()
        offers.look("Cape Town - Wikipedia", 0, True)
        self.assertEqual(offers.look("Cape Town - Wikipedia", 40, False), "")
        self.assertNotEqual(offers.look("Cape Town - Wikipedia", 70, False), "")

    def test_a_turn_with_no_answer_logs_the_real_time(self):
        data_dir(self)
        lines = []
        turn = turnlog.new(100.0)
        turn.update(first=100.8, end=101.47, trips=8, tools=["web_open"], tool_done=150.0)
        turnlog.write(turn, lines.append, 152.0)
        self.assertIn("total 52.00 s", lines[0])
        self.assertIn("no answer was spoken", lines[0])


if __name__ == "__main__":
    unittest.main()
