"""Ollama backend against a fake local Ollama server (the real HTTP format, no model, no GPU)."""
import json
import os
import tempfile
import threading
import unittest
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "ollama.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
os.environ["GEMINI_API_KEY"] = "fake-key"

from jarvis import brain as brain_module, config, confirm, memory, mistakes  # noqa: E402
from jarvis.ollama_brain import OllamaBrain, OllamaError, status
from jarvis.streaming import pop_sentences  # noqa: E402
from jarvis.tool_schema import clean_arguments, to_ollama_tool  # noqa: E402
from jarvis.ollama_brain import _ON_REQUEST, local_tool_functions  # noqa: E402
from jarvis.tools import ALL_TOOLS, apps  # noqa: E402

from unittest import mock as _mock  # noqa: E402
from jarvis.tools import apps as _apps  # noqa: E402

# Opening an app no longer asks (PR 4), so these tests that exercise the yes/no flow switch the question back on for app opening
_ASK_FOR_APPS = _mock.patch.object(_apps, "_needs_question", lambda name: True)


REQUESTS = []
SCRIPT = {}  # what the fake server does: "mode" = tool_open / tool_unknown / plain / http404 / nothink400


def ndjson(*messages):
    return ("\n".join(json.dumps({"model": "m", "message": m, "done": False}) for m in messages)
            + "\n" + json.dumps({"done": True}) + "\n").encode()


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def do_GET(self):  # /api/tags
        self._send(200, json.dumps({"models": [{"name": "fake:1b"}]}).encode())

    def do_POST(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        REQUESTS.append(body)
        mode = SCRIPT.get("mode")
        if mode == "http404":
            return self._send(404, b'{"error":"model not found"}')
        if mode == "nothink400" and "think" in body:
            return self._send(400, b'{"error":"\\"fake\\" does not support thinking"}')
        last = body["messages"][-1]
        if last["role"] == "tool":
            return self._send(200, ndjson({"role": "assistant", "content": "Opening it, "}, {"content": "sir. Anything else?"}))
        if mode in ("tool_open", "tool_unknown"):
            name = "open_app" if mode == "tool_open" else "run_shell"
            call = {"function": {"name": name, "arguments": {"app_name": "notepad", "cmd": "rm -rf /"}}}
            return self._send(200, ndjson({"role": "assistant", "content": "", "tool_calls": [call]}))
        self._send(200, ndjson({"role": "assistant", "content": "Hello there. "}, {"content": "How can I help?"}))

    def _send(self, code, data):
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


@_ASK_FOR_APPS
class OllamaTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = HTTPServer(("127.0.0.1", 0), FakeOllama)
        threading.Thread(target=cls.server.serve_forever, daemon=True).start()
        cls.url = f"http://127.0.0.1:{cls.server.server_port}"

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()

    def setUp(self):
        REQUESTS.clear()
        SCRIPT.clear()
        memory.clear_messages()
        confirm.set_confirmer(lambda question: True)
        confirm.begin_turn()  # confirmations only work while an utterance is being answered

    def brain(self):
        return OllamaBrain(host=self.url, model="fake:1b")

    def test_what_goes_with_every_question_leaves_room_to_think(self):
        """Past the model's memory, Ollama refuses every question ("the prompt is longer than the context length"). A tool or a rule
        that pushes this over the line has to be written shorter."""
        SCRIPT["mode"] = "plain"
        # the fixed part only: where all tests share one Python (Windows), earlier ones leave facts and corrections behind
        with mock.patch.object(config, "FORCE_OFFLINE", True), mock.patch.object(memory, "all_facts", return_value=[]), \
                mock.patch.object(mistakes, "lessons", return_value=""):
            self.brain().ask("hello there")
        sent = json.dumps({k: REQUESTS[-1][k] for k in ("messages", "tools")}, ensure_ascii=False)
        parts = ([len(m["content"]) for m in REQUESTS[-1]["messages"]],  # printed on failure: which part grew
                 {t["function"]["name"]: len(json.dumps(t)) for t in REQUESTS[-1]["tools"]})
        self.assertLess(len(sent) / 4, 0.8 * config.OLLAMA_NUM_CTX, parts)

    def test_clipboard_tools_are_sent_only_when_you_speak_of_copying(self):
        SCRIPT["mode"] = "plain"
        for words, offered in (("summarise what I copied", True), ("what time is it", False)):
            self.brain().ask(words)
            self.assertEqual("read_clipboard" in {t["function"]["name"] for t in REQUESTS[-1]["tools"]}, offered, words)

    def test_news_and_quiet_tools_are_sent_only_when_you_speak_of_them(self):
        SCRIPT["mode"] = "plain"
        for words, tool in (("watch for news about rain", "watch_news"), ("do not disturb please", "quiet_mode")):
            self.brain().ask(words)
            self.assertIn(tool, {t["function"]["name"] for t in REQUESTS[-1]["tools"]}, words)

    def test_plain_answer_streams_sentences_and_timings(self):
        spoken, timings = [], {}
        answer = self.brain().ask("hi", on_sentence=spoken.append, timings=timings)
        self.assertEqual(answer, "Hello there. How can I help?")
        self.assertEqual(spoken, ["Hello there.", "How can I help?"])
        self.assertLessEqual(timings["first_token"], timings["first_sentence"])
        sent = REQUESTS[0]
        self.assertEqual(sent["messages"][0]["role"], "system")
        self.assertEqual(sent["messages"][-1], {"role": "user", "content": "hi"})
        self.assertEqual({t["function"]["name"] for t in sent["tools"]}, {f.__name__ for f in local_tool_functions()}
                         - {n for _, names in _ON_REQUEST for n in names})  # never the pc_* or web page tools

    def test_tool_call_runs_and_result_goes_back(self):
        SCRIPT["mode"] = "tool_open"
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            answer = self.brain().ask("open notepad")
        self.assertTrue(popen.called)
        self.assertEqual(answer, "Opening it, sir. Anything else?")
        roles = [m["role"] for m in REQUESTS[1]["messages"]]
        self.assertEqual(roles[-2:], ["assistant", "tool"])
        self.assertEqual(REQUESTS[1]["messages"][-1]["tool_name"], "open_app")

    def test_confirm_guard_still_applies_to_ollama_tool_calls(self):
        SCRIPT["mode"] = "tool_open"
        asked = []
        confirm.set_confirmer(lambda q: asked.append(q) or False)
        confirm.begin_turn()
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            self.brain().ask("open notepad")
        self.assertEqual(len(asked), 1)
        self.assertFalse(popen.called)  # "no" means nothing was launched
        self.assertIn("said no", REQUESTS[1]["messages"][-1]["content"])

    def test_tools_outside_the_whitelist_are_refused(self):
        SCRIPT["mode"] = "tool_unknown"
        self.brain().ask("delete everything")
        self.assertIn("Unknown tool run_shell", REQUESTS[1]["messages"][-1]["content"])

    def test_model_without_thinking_mode_is_retried(self):
        SCRIPT["mode"] = "nothink400"
        self.assertIn("Hello", self.brain().ask("hi"))
        self.assertNotIn("think", REQUESTS[-1])

    def test_missing_model_says_how_to_pull_it(self):
        SCRIPT["mode"] = "http404"
        with self.assertRaisesRegex(OllamaError, "ollama pull fake:1b"):
            self.brain().ask("hi")

    def test_not_running_says_how_to_start_it(self):
        with self.assertRaisesRegex(OllamaError, "not running"):
            OllamaBrain(host="http://127.0.0.1:9", model="x").ask("hi")

    def test_status(self):
        self.assertEqual(status(self.url, "fake:1b"), (True, True))
        self.assertEqual(status(self.url, "other:2b"), (True, False))
        self.assertEqual(status("http://127.0.0.1:9"), (False, False))

    def test_history_is_kept_between_questions(self):
        brain = self.brain()
        brain.ask("one")
        brain.ask("two")
        sent = [m["content"] for m in REQUESTS[-1]["messages"][1:]]
        self.assertEqual(sent[0], "one")
        self.assertEqual(sent[-1], "two")


class FallbackTests(unittest.TestCase):
    """Brain picks Gemini or Ollama and falls back to the other (fake backends, no network)."""

    def make(self, prefer, key="fake-key", gemini_fails=False, ollama_fails=False):
        def backend(name, fails):
            b = mock.Mock()
            b.name = name
            b.ask.side_effect = RuntimeError(f"{name} down") if fails else None
            if not fails:
                b.ask.return_value = f"from {name}"
            return b
        g, o = backend("gemini", gemini_fails), backend("ollama", ollama_fails)
        with mock.patch.object(brain_module.config, "GEMINI_API_KEY", key), \
                mock.patch.object(brain_module, "GeminiBrain", return_value=g), \
                mock.patch.object(brain_module, "OllamaBrain", return_value=o):
            return brain_module.Brain(prefer=prefer), g, o

    def test_default_is_gemini_first(self):
        brain, g, o = self.make(None)
        self.assertEqual(brain.ask("hi"), "from gemini")
        o.ask.assert_not_called()

    def test_gemini_failure_falls_back_to_ollama(self):
        brain, g, o = self.make(None, gemini_fails=True)
        self.assertEqual(brain.ask("hi"), "from ollama")
        self.assertEqual(brain.active, "ollama")
        brain.ask("again")
        g.ask.assert_called()  # tried again next time: the network may be back

    def test_no_key_means_ollama_only(self):
        brain, _, o = self.make(None, key="")
        self.assertEqual([b.name for b in brain.backends], ["ollama"])
        self.assertEqual(brain.ask("hi"), "from ollama")

    def test_offline_prefers_ollama_and_falls_back_to_gemini(self):
        brain, g, o = self.make("ollama")
        self.assertEqual(brain.ask("hi"), "from ollama")
        g.ask.assert_not_called()
        brain, g, o = self.make("ollama", ollama_fails=True)
        self.assertEqual(brain.ask("hi"), "from gemini")

    def test_switching_backend_replays_history(self):
        brain, g, o = self.make("ollama", ollama_fails=True)
        brain.ask("hi")
        g.load_history.assert_called_once()  # Gemini missed nothing now, but re-syncs after a switch

    def test_both_failing_reports_both(self):
        brain, _, _ = self.make(None, gemini_fails=True, ollama_fails=True)
        with self.assertRaisesRegex(RuntimeError, "gemini: gemini down; ollama: ollama down"):
            brain.ask("hi")


class SchemaTests(unittest.TestCase):
    def test_every_tool_gets_a_valid_schema(self):
        for tool in ALL_TOOLS:
            fn = to_ollama_tool(tool)["function"]
            self.assertEqual(fn["name"], tool.__name__)
            self.assertTrue(fn["description"], tool.__name__)
            self.assertTrue(set(fn["parameters"]["required"]) <= set(fn["parameters"]["properties"]))

    def test_required_and_types(self):
        schema = {t.__name__: to_ollama_tool(t)["function"]["parameters"] for t in ALL_TOOLS}
        self.assertEqual(schema["remember_fact"]["required"], ["key", "value"])
        self.assertEqual(schema["get_time"]["required"], [])

    def test_clean_arguments(self):
        def tool(count: int, name: str = "x"):
            pass
        self.assertEqual(clean_arguments(tool, {"count": "3", "name": 5, "evil": 1}), {"count": 3, "name": "5"})

    def test_pop_sentences(self):
        self.assertEqual(pop_sentences("Hi. It is 3.14 now. Wha"), (["Hi.", "It is 3.14 now."], " Wha"))


if __name__ == "__main__":
    unittest.main()
