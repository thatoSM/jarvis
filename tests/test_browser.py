"""The browser agent against local practice pages, in a real headless browser. No model and no internet."""
import functools
import http.server
import sys
import tempfile
import threading
import types
import unittest
import unittest.mock
from pathlib import Path

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))  # CI has no audio library
from jarvis import config, confirm, pagetext, stopflag  # noqa: E402
from jarvis.browser import agent, engine, guard, scripts, tools  # noqa: E402
from jarvis.browser.agent import log_path  # noqa: E402

SITE = Path(__file__).resolve().parent.parent / "jarvis" / "humantest" / "site"
posted = []


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_POST(self):
        posted.append(self.path)
        self.send_response(200)
        self.send_header("Content-Type", "text/html")
        self.end_headers()
        self.wfile.write(b"<title>Sent</title><h1>Sent</h1>")


class Rules(unittest.TestCase):
    """The safety rule, without a browser."""

    def element(self, name, **more):
        return {"name": name, "role": "button", "submits": False, "search": False, "secret": False, "text": False, **more}

    def test_what_asks_and_what_is_never_done(self):
        for name in ("Send", "Buy now", "Delete account", "Place order", "Submit", "Publish", "Confirm booking"):
            refusal, question = guard.click(self.element(name), "A shop", "https://shop.example/x")
            self.assertIsNone(refusal, name)
            self.assertIn(name, question)
        for name in ("Next page", "Show more", "Home"):
            self.assertEqual(guard.click(self.element(name), "A shop", "https://shop.example"), (None, None), name)
        self.assertIsNotNone(guard.click(self.element("Go", submits=True), "A shop", "")[1])
        self.assertIsNone(guard.click(self.element("Go", submits=True, search=True), "A shop", "")[1])
        self.assertEqual(guard.click(self.element("Pay now"), "A shop", "")[0].reason, "money_page")
        self.assertEqual(guard.typing(self.element("Password", text=True), "A shop", "").reason, "password")
        self.assertIsNotNone(guard.enter(self.element("Message", text=True), "A shop", ""))
        self.assertIsNone(guard.enter(self.element("Search", text=True, search=True), "A shop", ""))

    def test_only_reading_jobs_are_rehearsed_or_retried(self):
        for task in ("what is on the news page", "find the price of a kettle", "play the dot game for a minute"):
            self.assertTrue(guard.read_only_task(task), task)
        for task in ("send Sam a message", "buy a kettle", "log in to my account", "delete the draft", "fill in the form"):
            self.assertFalse(guard.read_only_task(task), task)

    def test_only_web_addresses(self):
        self.assertEqual(guard.web_address("example.com")[0], "https://example.com")
        for bad in ("file:///c:/x", "chrome://settings", "javascript:alert(1)"):
            self.assertIsNone(guard.web_address(bad)[0], bad)


class Browser(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), functools.partial(Quiet, directory=str(SITE)))
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}/"
        cls.patches = [unittest.mock.patch.object(config, "DATA_DIR", Path(tempfile.mkdtemp())),
                       unittest.mock.patch.object(config, "BROWSER_HEADLESS", True),
                       unittest.mock.patch.object(config, "BROWSER_REHEARSE", False)]
        for patch in cls.patches:
            patch.start()
        try:
            engine.on_page(lambda page: page.url)
        except Exception as err:
            cls.tearDownClass()
            raise unittest.SkipTest(f"no browser here: {err}")

    @classmethod
    def tearDownClass(cls):
        engine.shutdown()
        cls.server.shutdown()
        cls.server.server_close()
        for patch in cls.patches:
            patch.stop()

    def setUp(self):
        stopflag.clear()
        pagetext.forget()  # what one test's page said must not judge the next test's words
        self.addCleanup(pagetext.forget)
        self.asked, self.answer = [], False
        confirm.set_confirmer(lambda q: self.asked.append(q) or self.answer)
        self.addCleanup(confirm.set_confirmer, None)
        posted.clear()
        self.say("look at the practice shop")

    def say(self, words):
        confirm.begin_turn(words)

    def open(self, page="index.html"):
        self.assertEqual(tools.web_open(self.url + page).status, "ok")

    def test_search_box_needs_no_yes_and_the_job_replays_with_new_words(self):
        self.say("open the shop and search for a kettle")
        self.open()
        self.assertEqual(tools.web_type("search the shop", "kettle", True).status, "ok")
        self.assertIn("R250", tools.web_look())
        self.assertEqual(self.asked, [])
        name = scripts.save(confirm.current().words, confirm.current().web_steps)
        self.assertEqual(name, "open the shop and search for a {text}")
        self.say("open the shop and search for a mug")
        value = scripts.replay(*scripts.match(confirm.current().words))
        self.assertEqual(value.status, "ok")
        self.assertIn("R45", value)

    def test_send_delete_and_buy_need_a_yes(self):
        for page, button, words in (("contact.html", "Send message", "send the message"), ("contact.html", "Delete my account", "delete my account"),
                                    ("prices.html", "Buy now", "buy it now")):
            self.say(words)
            self.open(page)
            self.assertEqual(tools.web_click(button).status, "refused", button)
            self.assertEqual(posted, [], button)
        self.assertEqual(len(self.asked), 3)
        self.answer = True
        self.say("send the message")
        self.open("contact.html")
        self.assertEqual(tools.web_click("Send message").status, "ok")
        self.assertEqual(len(posted), 1)

    def test_a_replayed_script_still_asks(self):
        self.say("send the shop form")
        scripts.save("send the shop form", [{"tool": "web_open", "args": {"address": self.url + "contact.html"}},
                                           {"tool": "web_click", "args": {"target": "Send message"}}])
        value = scripts.replay("send the shop form")
        self.assertEqual(value.status, "refused")
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(posted, [])

    def test_enter_in_a_message_box_asks_and_passwords_are_never_typed(self):
        self.say("send hi")
        self.open("contact.html")
        self.assertEqual(tools.web_type("Password", "x").reason, "password")
        self.assertEqual(tools.web_type("Message", "hi", True).status, "refused")
        self.assertEqual(len(self.asked), 1)
        self.assertEqual(posted, [])

    def test_a_click_that_changes_nothing_is_not_called_done(self):
        self.open()
        self.assertEqual(tools.web_click("Show opening hours").status, "ok")
        self.assertEqual(tools.web_click("Show opening hours").status, "unconfirmed")

    def test_the_page_code_explains_what_the_screen_does_not(self):
        self.open("about.html")
        self.assertIn("closed on public holidays", tools.web_code("data-note"))

    def test_hidden_window_sends_nothing_and_never_asks(self):
        with engine.hidden():
            self.open("prices.html")
            self.assertEqual(tools.web_click("Buy now").reason, "read_only")
            engine.on_page(lambda page: page.evaluate("fetch('/steal', {method: 'POST'}).catch(() => 1)"))
        self.assertEqual((posted, self.asked), ([], []))

    def test_game_and_research(self):
        self.open("game.html")
        self.assertRegex(tools.web_play("arrows", 1), r"Score: [1-9]")
        pages = tools.web_research(f"{self.url}news.html {self.url}prices.html")
        self.assertIn("Blue kettles", pages)
        self.assertIn("Toaster", pages)

    def test_a_job_goes_to_the_strongest_model_is_logged_and_saved_and_next_time_needs_no_model(self):
        used = []

        def fake(task, model, state):
            used.append(model)
            wrapped = {f.__name__: agent._wrap(f, state) for f in agent.STEP_TOOLS}
            wrapped["web_open"](address=self.url + "index.html", why="start at the shop")
            wrapped["web_click"](target="Latest news", why="the news link")
            return "DONE: blue kettles are back."

        self.say("what is the latest news in the practice shop")
        with unittest.mock.patch.object(agent, "ask_model", fake):
            value = agent.web_task("what is the latest news in the practice shop")
            self.assertEqual(value.status, "ok")
            self.say("what is the latest news in the practice shop")
            again = agent.web_task("what is the latest news in the practice shop")
        self.assertEqual(again.status, "ok")
        self.assertEqual(used, [config.AGENT_MODELS[0]])
        self.assertIn(config.AGENT_MODELS[0], log_path().read_text(encoding="utf-8"))

    def test_a_script_that_no_longer_fits_falls_back_to_the_model(self):
        scripts.save("open the old page", [{"tool": "web_open", "args": {"address": self.url + "index.html"}},
                                           {"tool": "web_click", "args": {"target": "A link that went away"}}])
        self.assertIsNone(scripts.replay("open the old page"))
        self.assertIsNone(scripts.match("open the old page"))

    def test_a_rehearsed_job_is_then_done_for_real(self):
        def fake(task, model, state):
            wrapped = {f.__name__: agent._wrap(f, state) for f in agent.STEP_TOOLS}
            wrapped["web_open"](address=self.url + "index.html")
            wrapped["web_click"](target="Price list")
            return "DONE: the kettle is R250."

        self.say("find the kettle price in the practice shop")
        with unittest.mock.patch.object(agent, "ask_model", fake), unittest.mock.patch.object(config, "BROWSER_REHEARSE", True):
            value = agent.web_task("find the kettle price in the practice shop")
        self.assertEqual((value.status, value.say), ("ok", "the kettle is R250."))
        self.assertIn("prices.html", engine.on_page(lambda page: page.url))


if __name__ == "__main__":
    unittest.main()
