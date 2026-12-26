"""web_lookup: plain code finds the answer, no model at every step. Page contents are made up: the repository is public."""
import functools
import http.server
import threading
import time
import unittest
import unittest.mock

from jarvis import brain, config, confirm, ollama_api, pagetext, request, stopflag
from jarvis import result as res
from jarvis.browser import agent, engine, lookup
from jarvis.humantest import realcheck
from test_replay_1224b import data_dir, patched

HOME = """<title>Some Shop</title><h1>All books</h1><nav><a href="/about.html">About</a></nav>
<article><h3><a href="/lamp.html" title="A Lamp in the Cellar">A Lamp in the ...</a></h3>
<h3><a href="/other.html" title="Another Book">Another ...</a></h3></article>"""
ITEM = """<title>A Lamp in the Cellar | Some Shop</title><main><h1>A Lamp in the Cellar</h1><p>£12.34</p><p>In stock. A story about a lamp,
told slowly, by nobody in particular, in a cellar that nobody visits any more, for a very long time indeed.</p>
<table><tr><th>Price (incl. tax)</th><td>£12.34</td></tr></table></main>"""
SEARCH = """<title>Some Encyclopedia</title><h1>Welcome</h1><form action="/results.html" role="search"><input type="search" name="q"></form>"""
RESULTS = """<title>Search results</title><h1>Search results</h1><main><h2><a href="/hill.html">Round Hill</a></h2></main>"""
HILL = """<title>Round Hill - Some Encyclopedia</title><main id="mw-content-text"><h1>Round Hill</h1>
<p>Round Hill is a hill near the sea. It is popular with walkers and has been for a great many years, say people who walk on it.</p>
<p>The town below was founded in 1850.</p><table><tr><th colspan=2>Round Hill</th></tr><tr><th>Elevation</th><td>321 m<sup>[2]</sup></td></tr></table></main>"""


class Words(unittest.TestCase):
    def test_the_ten_real_jobs_are_read_from_your_words(self):
        got = [lookup.lookup_job(words) for words, _ in realcheck.JOBS]
        self.assertEqual(got, [("en.wikipedia.org", "GTX 1660 Super"), ("en.wikipedia.org", "Nelson Mandela"),
                               ("en.wikipedia.org", "Table Mountain"), ("en.wikipedia.org", "Lesotho"), ("en.wikipedia.org", "Linux"),
                               ("python.org", ""), ("pypi.org", "requests"), ("developer.mozilla.org", "HTTP 404"),
                               ("books.toscrape.com", "A Light in the Attic"), ("quotes.toscrape.com", "")])

    def test_jobs_that_need_clicking_are_not_lookups(self):
        for words in ("go to wikipedia and click the first link then tell me what it says", "open youtube and search cats",
                      "go to some-shop.com, add to basket the lamp and tell me the price", "what is the time"):
            self.assertIsNone(lookup.lookup_job(words), words)

    def test_the_best_sentence_is_the_one_that_answers(self):
        ranked = lookup.rank("tell me who said the first quote", "", [], ["Quotes to read", "“A made up line.”",
                                                                          "by Some Person (about)", "Tags: made up"])
        self.assertEqual(ranked[0][1], "by Some Person (about)")

    def test_a_card_number_like_1660_is_not_a_year(self):
        ranked = lookup.rank("what date did it launch", "GTX 1660", [], ["The GTX 1660 was released later.",
                                                                           "On March 3, 2019 the GTX 1660 was released."])
        self.assertIn("2019", ranked[0][1])


class Handler(http.server.SimpleHTTPRequestHandler):
    """The made-up site, plus two addresses that behave like a slow evening."""

    def do_GET(self):
        if self.path == "/silent.html":  # nothing comes back
            time.sleep(4)
        elif self.path == "/half.html":  # the text is there at once, the rest of the page never comes
            self.send_response(200)
            self.send_header("Content-Type", "text/html")
            self.end_headers()
            self.wfile.write(HILL.replace("</main>", "").encode() + b" " * 4096)
            self.wfile.flush()
            time.sleep(4)
        else:
            super().do_GET()

    def log_message(self, *a):
        pass


class Pages(unittest.TestCase):
    def setUp(self):
        folder = data_dir(self)
        for name, text in (("index.html", HOME), ("lamp.html", ITEM), ("search.html", SEARCH), ("results.html", RESULTS),
                           ("hill.html", HILL)):
            (folder / name).write_text(text, encoding="utf-8")
        handler = functools.partial(Handler, directory=str(folder))
        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        self.url = f"http://127.0.0.1:{server.server_port}/"
        patched(self, config, "BROWSER_HEADLESS", True)
        patched(self, agent, "ask_model", lambda *a: self.fail("a lookup calls no model"))
        stopflag.clear()
        stopflag.begin_task()
        pagetext.forget()
        confirm.begin_turn("how much does the lamp cost")
        self.addCleanup(confirm.end_turn)
        self.addCleanup(engine.shutdown)
        try:
            engine.on_page(lambda page: page.goto(self.url + "index.html"))
        except Exception as err:
            raise unittest.SkipTest(f"no browser here: {err}")

    def test_it_opens_the_result_and_returns_text_rows_and_address(self):
        value = lookup.web_lookup(self.url + "index.html", "A Lamp in the Cellar", "what does it cost")
        self.assertEqual(value.status, "ok", value)
        self.assertIn("lamp.html", value)
        self.assertIn("£12.34", value)
        self.assertIn("£12.34", value.say)
        self.assertIn("That is from the page A Lamp in the Cellar", value.say)

    def test_it_uses_the_sites_search_box(self):
        value = lookup.web_lookup(self.url + "search.html", "Round Hill", "how high is it")
        self.assertIn("hill.html", value)
        self.assertIn("Elevation", value.say)
        self.assertIn("321 m", value.say)

    def test_a_site_that_never_answers_is_given_up_on_in_time_and_he_says_so(self):
        patched(self, lookup, "READ_SECONDS", 1.5)
        began = time.monotonic()
        value = lookup.web_lookup(self.url + "silent.html", "", "how high is it")
        self.assertLess(time.monotonic() - began, 2.5)
        self.assertEqual((value.status, value.reason), ("failed", "timeout"), value)
        self.assertIn("did not get the answer", value.say)

    def test_a_page_that_never_finishes_loading_is_read_as_far_as_it_got(self):
        patched(self, lookup, "READ_SECONDS", 2.0)
        began = time.monotonic()
        value = lookup.web_lookup(self.url + "half.html", "", "how high is it")
        self.assertLess(time.monotonic() - began, 3.0)
        self.assertIn("321 m", value.say)


class NobodyToAsk(unittest.TestCase):
    PAGE = res.ok("Page text", "read the page", say="It is 321 m. That is from the page Round Hill.")

    def test_every_model_down_reads_the_sentence_out(self):
        patched(self, ollama_api, "answer", unittest.mock.Mock(side_effect=ollama_api.OllamaUnavailable("off")))
        self.assertEqual(lookup.local_answer("how high", self.PAGE), self.PAGE.say)

    def test_live_down_uses_ollama_on_the_same_text(self):
        asked = []
        patched(self, ollama_api, "answer", lambda prompt, system="", timeout=None: asked.append(prompt) or "321 metres, from Round Hill.")
        self.assertEqual(lookup.local_answer("how high", self.PAGE), "321 metres, from Round Hill.")
        self.assertIn("Page text", asked[0])

    def test_with_no_time_left_the_sentence_is_read_out_at_once(self):
        patched(self, ollama_api, "answer", lambda *a, **k: self.fail("too late to ask a model"))
        page = res.ok("Page text", "read the page", say="It is 321 m.")
        page.answer_by = time.monotonic()
        self.assertEqual(lookup.local_answer("how high", page), "It is 321 m.")

    def test_a_busy_gemini_is_not_asked_again_once_the_page_is_read(self):
        class Busy(Exception):
            code = 429

        calls = []

        def ask_once(*_a):
            calls.append(1)
            confirm.current().record("web_lookup", {}, self.PAGE)
            raise Busy("429 RESOURCE_EXHAUSTED")

        g = brain.GeminiBrain.__new__(brain.GeminiBrain)
        g._ask_once, g._use, g.clock = ask_once, lambda model: None, lambda: 0.0
        confirm.begin_turn("how high is it")
        self.addCleanup(confirm.end_turn)
        with self.assertRaises(Busy):
            g.ask("how high is it")
        self.assertEqual(len(calls), 1)

    def test_no_free_model_means_none_is_retried(self):
        patched(self, config, "AGENT_MODELS", ["a"])
        patched(self, agent, "_dead", {"a": float("inf")})
        self.assertEqual(agent.chain(), [])
        self.assertIsNone(lookup.in_request(request.Request("x")))


if __name__ == "__main__":
    unittest.main()
