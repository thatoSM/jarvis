"""StudyStash search tests. No network: jarvis.tools.studystash._open is replaced by a fake."""
import io
import os
import sys
import tempfile
import types
import unittest
import urllib.error
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
for name in ("google", "google.genai", "dotenv", "ddgs"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None
sys.modules["ddgs"].DDGS = object

from jarvis import memory  # noqa: E402
from jarvis.tools import studystash  # noqa: E402
from jarvis.tools.notes import add_note  # noqa: E402

ENV = {"STUDYSTASH_URL": "https://stash.test/", "STUDYSTASH_TOKEN": "good",
       "STUDYSTASH_EMAIL": "", "STUDYSTASH_PASSWORD": ""}
HIT = {"items": [{"type": "note", "title": "Derivatives", "snippet": "d/dx x^2 = 2x"}]}


def http_error(code):
    return urllib.error.HTTPError("https://stash.test", code, "x", {}, io.BytesIO(b""))


class FakeServer:
    """Replays a list of results; an Exception in the list is raised, anything else returned."""
    def __init__(self, *results):
        self.results, self.calls = list(results), []

    def __call__(self, req, timeout):
        self.calls.append((req.full_url, req.get_header("Authorization"), timeout))
        r = self.results.pop(0)
        if isinstance(r, Exception):
            raise r
        return r


class StudyStashTests(unittest.TestCase):
    def setUp(self):
        with memory.db():
            memory.db().execute("DELETE FROM notes")
        add_note("maths", "derivative of x squared is 2x")
        studystash._token = None

    def run_search(self, server, env=ENV):
        out = io.StringIO()
        with mock.patch.dict(os.environ, env), mock.patch.object(studystash, "_open", server), \
                mock.patch("sys.stdout", out):
            return studystash.search_studystash("derivative"), out.getvalue(), server

    def test_success_sends_bearer_token_and_formats(self):
        result, printed, server = self.run_search(FakeServer(HIT))
        self.assertEqual(result, "[note] Derivatives: d/dx x^2 = 2x")
        url, auth, _ = server.calls[0]
        self.assertEqual(url, "https://stash.test/api/items?q=derivative")
        self.assertEqual(auth, "Bearer good")
        self.assertNotIn("waking", printed)

    def test_no_url_falls_back_to_local_notes(self):
        server = FakeServer()
        result, _, _ = self.run_search(server, {**ENV, "STUDYSTASH_URL": ""})
        self.assertIn("StudyStash unavailable", result)
        self.assertIn("derivative of x squared", result)
        self.assertEqual(server.calls, [])

    def test_bad_token_falls_back_without_retrying(self):
        result, printed, server = self.run_search(FakeServer(http_error(401)))
        self.assertIn("rejected", result)
        self.assertIn("derivative of x squared", result)
        self.assertEqual(len(server.calls), 1)
        self.assertNotIn("waking", printed)

    def test_expired_token_logs_in_again(self):
        env = {**ENV, "STUDYSTASH_EMAIL": "a@b.c", "STUDYSTASH_PASSWORD": "pw"}
        server = FakeServer(http_error(401), {"access_token": "fresh"}, HIT)
        result, _, server = self.run_search(server, env)
        self.assertEqual(result, "[note] Derivatives: d/dx x^2 = 2x")
        self.assertTrue(server.calls[1][0].endswith("/api/auth/login"))
        self.assertEqual(server.calls[2][1], "Bearer fresh")

    def test_cold_start_retries_with_longer_timeout(self):
        server = FakeServer(TimeoutError("timed out"), http_error(503), HIT)
        result, printed, server = self.run_search(server)
        self.assertEqual(result, "[note] Derivatives: d/dx x^2 = 2x")
        self.assertEqual([c[2] for c in server.calls], [8, 30, 60])
        self.assertEqual(printed.count("waking StudyStash…"), 2)

    def test_gives_up_after_all_retries_and_uses_local_notes(self):
        server = FakeServer(*[TimeoutError("timed out")] * 3)
        result, _, _ = self.run_search(server)
        self.assertIn("server not responding", result)
        self.assertIn("derivative of x squared", result)

    def test_empty_result(self):
        result, _, _ = self.run_search(FakeServer({"items": []}))
        self.assertEqual(result, "StudyStash has no items matching that.")


if __name__ == "__main__":
    unittest.main()
