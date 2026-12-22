"""Wikipedia tool and local notes search. No network and no Ollama: _get / _post are replaced."""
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

from jarvis import memory, ollama_api, rag  # noqa: E402
from jarvis.tools import studystash, wikipedia  # noqa: E402
from jarvis.tools.notes import add_note, search_notes  # noqa: E402

OFFLINE = urllib.error.URLError("no wifi")


def http_error(code):
    return urllib.error.HTTPError("https://x.test", code, "x", {}, io.BytesIO(b""))


class WikipediaTests(unittest.TestCase):
    def test_online_returns_the_article_summary(self):
        replies = [{"pages": [{"key": "Alan_Turing"}]}, {"title": "Alan Turing", "extract": "English mathematician."}]
        urls = []
        with mock.patch.object(wikipedia, "_get", side_effect=lambda url: urls.append(url) or replies.pop(0)):
            result = wikipedia.wikipedia_lookup("alan turing")
        self.assertEqual(result, "Alan Turing (Wikipedia): English mathematician.")
        self.assertIn("/search/title?q=alan+turing", urls[0])
        self.assertTrue(urls[1].endswith("/page/summary/Alan_Turing"))

    def test_no_article(self):
        with mock.patch.object(wikipedia, "_get", return_value={"pages": []}):
            self.assertIn("no article", wikipedia.wikipedia_lookup("qwertyzzz"))
        with mock.patch.object(wikipedia, "_get", side_effect=http_error(404)):
            self.assertIn("no article", wikipedia.wikipedia_lookup("x"))

    def test_offline_uses_ollama_and_says_unverified(self):
        with mock.patch.object(wikipedia, "_get", side_effect=OFFLINE), \
                mock.patch.object(ollama_api, "answer", return_value="A thing.") as ans:
            result = wikipedia.wikipedia_lookup("thing")
        self.assertIn("Offline", result)
        self.assertIn("UNVERIFIED", result)
        self.assertIn("A thing.", result)
        self.assertEqual(ans.call_count, 1)

    def test_offline_and_no_ollama_says_so(self):
        with mock.patch.object(wikipedia, "_get", side_effect=OFFLINE), \
                mock.patch.object(ollama_api, "answer", side_effect=ollama_api.OllamaUnavailable("down")):
            result = wikipedia.wikipedia_lookup("thing")
        self.assertIn("Offline", result)
        self.assertNotIn("UNVERIFIED answer", result)

    def test_rate_limit_counts_as_unavailable_not_missing(self):
        with mock.patch.object(wikipedia, "_get", side_effect=http_error(429)), \
                mock.patch.object(ollama_api, "answer", return_value="ok"):
            self.assertIn("UNVERIFIED", wikipedia.wikipedia_lookup("thing"))


def fake_embed(texts, timeout=30):
    """Topic axes: [physics, cooking, other]. Words decide the vector, like a tiny embedding model."""
    out = []
    for text in texts:
        t = text.lower()
        out.append([float(any(w in t for w in ("force", "newton", "physics"))),
                    float(any(w in t for w in ("cook", "recipe", "bake"))), 0.1])
    return out


class RagTests(unittest.TestCase):
    def setUp(self):
        with memory.db():
            memory.db().execute("DELETE FROM notes")
        rag._db().execute("DELETE FROM note_vectors")
        ollama_api._down_until = 0.0

    def test_search_by_meaning_offline(self):
        add_note("physics", "Newton: force equals mass times acceleration")
        add_note("food", "Recipe for baking bread")
        with mock.patch.object(ollama_api, "embed", side_effect=fake_embed):
            result = search_notes("what is force")
        self.assertIn("by meaning", result)
        self.assertIn("Newton", result)
        self.assertNotIn("bread", result)

    def test_only_new_notes_are_embedded(self):
        add_note("physics", "force")
        with mock.patch.object(ollama_api, "embed", side_effect=fake_embed) as emb:
            rag.sync()
            rag.sync()
            self.assertEqual(emb.call_count, 1)
            add_note("food", "recipe")
            rag.sync()
            self.assertEqual(emb.call_count, 2)
            self.assertEqual(len(emb.call_args[0][0]), 1)

    def test_deleted_note_vector_is_dropped(self):
        add_note("physics", "force")
        with mock.patch.object(ollama_api, "embed", side_effect=fake_embed):
            rag.sync()
            with memory.db():
                memory.db().execute("DELETE FROM notes")
            rag.sync()
        self.assertEqual(rag._db().execute("SELECT COUNT(*) FROM note_vectors").fetchone()[0], 0)

    def test_a_word_match_never_waits_for_ollama(self):
        add_note("physics", "Newton and force")
        with mock.patch.object(ollama_api, "embed") as emb:
            result = search_notes("Newton")
        self.assertIn("Newton", result)
        emb.assert_not_called()

    def test_a_slow_model_is_cut_off_inside_the_budget(self):
        add_note("physics", "Newton and force")
        waits = []

        def slow(texts, timeout=30):
            waits.append(timeout)
            raise ollama_api.OllamaUnavailable("timed out")
        with mock.patch.object(ollama_api, "embed", side_effect=slow), mock.patch.object(ollama_api, "warm_embed") as warm:
            self.assertIn("not available", search_notes("gravity"))
        self.assertLessEqual(max(waits), rag.BUDGET)
        self.assertLess(rag.BUDGET, 3)
        warm.assert_called_once()

    def test_down_is_remembered_so_tools_stay_fast(self):
        with mock.patch.object(ollama_api, "_post", side_effect=OFFLINE) as post:
            for _ in range(3):
                with self.assertRaises(ollama_api.OllamaUnavailable):
                    ollama_api.embed(["x"])
        self.assertEqual(post.call_count, 1)

    def test_studystash_fallback_uses_local_rag_and_says_so(self):
        add_note("physics", "Newton: force equals mass times acceleration")
        env = {"STUDYSTASH_URL": "", "STUDYSTASH_TOKEN": "", "STUDYSTASH_EMAIL": "", "STUDYSTASH_PASSWORD": ""}
        with mock.patch.dict(os.environ, env), mock.patch.object(ollama_api, "embed", side_effect=fake_embed):
            result = studystash.search_studystash("what is force")
        self.assertIn("StudyStash unavailable", result)
        self.assertIn("searched offline", result)
        self.assertIn("by meaning", result)
        self.assertIn("Newton", result)


if __name__ == "__main__":
    unittest.main()
