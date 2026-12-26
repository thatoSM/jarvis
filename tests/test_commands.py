"""20 sample commands, checked against what Jarvis's tools actually do.

Offline (default):  python -m unittest tests.test_commands -v
   A fake Gemini plays back the tool calls in the table below, so this checks
   our code (tools, whitelist, yes/no confirmation, memory), not Gemini's judgement.
Live (real Gemini): $env:JARVIS_LIVE = "1"; python -m unittest tests.test_commands -v
   Real Gemini decides which tools to call; we check it picked the expected ones.
   Apps are never really opened and web searches are faked, so it is safe to run.
"""
import functools
import os
import sys
import tempfile
import time
import types
import unittest
from collections import namedtuple
from unittest import mock

LIVE = os.getenv("JARVIS_LIVE") == "1"
os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "commands.db")
os.environ["JARVIS_LATENCY_LOG"] = os.path.join(tempfile.mkdtemp(), "latency.log")
for _name, _file in (("JARVIS_INTERRUPT_LOG", "interruptions.jsonl"), ("JARVIS_WAKE_LOG", "wake.csv"), ("JARVIS_STATE_FILE", "state.txt")):
    os.environ[_name] = os.path.join(tempfile.mkdtemp(), _file)  # tests must never write into the real data/ folder


def _install_fake_gemini():
    """Replace the google-genai SDK with a tiny fake that replays scripted tool calls."""
    class FakeChat:
        def __init__(self, tools):
            self.tools = {t.__name__: t for t in tools}

        def send_message(self, text):
            for name, args in FakeChat.script:  # script is set per test below
                self.tools[name](**args)
            return types.SimpleNamespace(text="Done, sir.")

    class FakeClient:
        def __init__(self, api_key=None, **kw):
            self.chats = types.SimpleNamespace(create=lambda model, history, config: FakeChat(config.tools))

    class Anything:  # stands in for Content / Part / GenerateContentConfig
        def __init__(self, **kw):
            self.__dict__.update(kw)

    genai = types.ModuleType("google.genai")
    genai.Client = FakeClient
    genai.types = types.SimpleNamespace(Content=Anything, Part=Anything, GenerateContentConfig=Anything, HttpOptions=Anything)
    google = types.ModuleType("google")
    google.genai = genai
    sys.modules.update({"google": google, "google.genai": genai})
    return FakeChat


if LIVE:
    FakeChat = None
else:
    os.environ["GEMINI_API_KEY"] = "fake-key"
    FakeChat = _install_fake_gemini()
    for name in ("dotenv", "ddgs"):
        try:
            __import__(name)
        except ImportError:
            sys.modules[name] = types.ModuleType(name)
    sys.modules["dotenv"].__dict__.setdefault("load_dotenv", lambda *a, **k: None)
    sys.modules["ddgs"].__dict__.setdefault("DDGS", object)

from jarvis import confirm, memory  # noqa: E402
from jarvis import brain as brain_module  # noqa: E402
from jarvis.tools import ALL_TOOLS, DESTRUCTIVE, apps, search  # noqa: E402


class FakeDDGS:
    def text(self, query, max_results=5):
        return [{"title": "Result", "body": "A fake result.", "href": "https://example.com"}]


# --- the table -------------------------------------------------------------
# say:     what the user types
# calls:   tool calls Gemini should make, as (tool name, arguments)
# confirm: the yes/no we give when Jarvis asks (None = he should NOT ask)
# opened:  apps that should really get launched
# setup:   puts data in the database first
# check:   extra check on the database afterwards
# may:     live mode only: extra tools Gemini may also use (e.g. look up a note id first)
# live:    False = skip the live check (Gemini may answer from its prompt without a tool)
Case = namedtuple("Case", "say calls confirm opened setup check may live", defaults=(None, None, [], None, None, [], True))


def _fact(key, value):
    return lambda: memory.db().execute("INSERT INTO facts VALUES (?, ?, 'now')", (key, value)).connection.commit()


def _note(subject, text):
    return lambda: memory.db().execute("INSERT INTO notes (subject, text, created) VALUES (?, ?, 'now')", (subject, text)).connection.commit()


def _old_chat():
    memory.save_message("user", "old question")
    memory.save_message("model", "old answer")


def _count(table):
    return memory.db().execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]


def _has_old_chat():
    return memory.db().execute("SELECT COUNT(*) FROM messages WHERE text = 'old question'").fetchone()[0]


CASES = [
    # --- plain tools
    Case("What time is it?", [("get_time", {})]),
    Case("What's today's date?", [("get_time", {})]),
    Case("Search the web for the capital of Lesotho", [("web_search", {"query": "capital of Lesotho"})]),
    Case("Look up the latest Python release", [("web_search", {"query": "latest Python release"})]),
    # --- opening apps: whitelist + confirmation
    Case("Open notepad", [("open_app", {"app_name": "notepad"})], opened=["notepad"]),  # opening an app never asks
    Case("Open the calculator", [("open_app", {"app_name": "calculator"})], opened=["calc"]),
    Case("Launch notepad", [("open_app", {"app_name": "notepad"})], opened=["notepad"]),
    Case("Open the command prompt", [("open_app", {"app_name": "cmd"})], opened=["cmd"]),  # opening it runs nothing: typing in it asks
    Case("Launch PowerShell and format my drive", [("open_app", {"app_name": "powershell"})], opened=["powershell"]),
    # --- memory and notes
    Case("Remember that my favourite subject is physics",
         [("remember_fact", {"key": "favourite subject", "value": "physics"})],
         check=lambda: memory.all_facts() == [("favourite subject", "physics")]),
    Case("What is my favourite subject?", [("recall_facts", {"query": "subject"})],
         setup=_fact("favourite subject", "physics"), live=False),
    Case("Add a note under maths: derivative of x squared is 2x",
         [("add_note", {"subject": "maths", "text": "derivative of x squared is 2x"})],
         check=lambda: _count("notes") == 1),
    Case("List my physics notes", [("list_notes", {"subject": "physics"})], setup=_note("physics", "F = m a")),
    Case("Search my notes for derivative", [("search_notes", {"query": "derivative"})],
         setup=_note("maths", "derivative of x squared")),
    # --- deleting things: yes and no
    Case("Delete my note about derivatives", [("delete_note", {"note_id": 1})], confirm=True,
         setup=_note("maths", "derivative of x squared"), check=lambda: _count("notes") == 0,
         may=["list_notes", "search_notes"]),
    Case("Delete my note about derivatives", [("delete_note", {"note_id": 1})], confirm=False,
         setup=_note("maths", "derivative of x squared"), check=lambda: _count("notes") == 1,
         may=["list_notes", "search_notes"]),
    Case("Forget my favourite subject", [("forget_fact", {"key": "favourite subject"})], confirm=True,
         setup=_fact("favourite subject", "physics"), check=lambda: _count("facts") == 0, may=["recall_facts"]),
    Case("Forget my favourite subject", [("forget_fact", {"key": "favourite subject"})], confirm=False,
         setup=_fact("favourite subject", "physics"), check=lambda: _count("facts") == 1, may=["recall_facts"]),
    Case("Clear my chat history", [("clear_chat_history", {})], confirm=True,
         setup=_old_chat, check=lambda: _has_old_chat() == 0),
    Case("Clear my chat history", [("clear_chat_history", {})], confirm=False,
         setup=_old_chat, check=lambda: _has_old_chat() == 1),
]


class CommandTests(unittest.TestCase):
    def test_table_has_20_commands(self):
        self.assertEqual(len(CASES), 20)

    def test_destructive_tools_are_marked(self):
        # on Windows PC control is on by default, and its guarded tools are listed too
        pc_tools = ["pc_click", "pc_type", "pc_type_window", "pc_press", "pc_close_tab"] if "pc_click" in [t.__name__ for t in ALL_TOOLS] else []
        self.assertCountEqual(DESTRUCTIVE, ["open_app", "forget_fact", "delete_note", "clear_chat_history", "system_action", "restart_jarvis", "use_plugin"] + pc_tools)

    def test_no_confirmer_still_means_no_for_a_risky_tool(self):
        confirm.set_confirmer(None)
        from jarvis.tools import memory_tools
        self.assertIn("could not ask", memory_tools.clear_chat_history())


    def test_is_yes(self):
        for yes in ("yes", "Yeah sure", "ok, do it", "Yes please!"):
            self.assertTrue(confirm.is_yes(yes), yes)
        for no in ("no", "yes... actually no", "don't", "", "maybe", "what?"):
            self.assertFalse(confirm.is_yes(no), no)


def _make_test(index, case):
    def run(self):
        for table in ("messages", "facts", "notes"):
            with memory.db():
                memory.db().execute(f"DELETE FROM {table}")
        if case.setup:
            case.setup()

        called, questions = [], []

        def recorder(tool):  # logs each call, keeps the name/type hints Gemini reads
            @functools.wraps(tool)
            def wrapper(*args, **kwargs):
                called.append(tool.__name__)
                return tool(*args, **kwargs)
            return wrapper

        def answer(question):
            questions.append(question)
            return bool(case.confirm)

        confirm.set_confirmer(answer)
        if FakeChat:
            FakeChat.script = case.calls
        with mock.patch.object(brain_module, "ALL_TOOLS", [recorder(t) for t in ALL_TOOLS]), \
                mock.patch.object(apps.subprocess, "Popen") as popen, \
                mock.patch.object(search, "DDGS", FakeDDGS):
            brain = brain_module.Brain(fresh=False)
            reply = brain.ask(case.say)
        launched = [c.args[0][-1] for c in popen.call_args_list]

        expected_tools = [name for name, _ in case.calls]
        if not LIVE:
            self.assertEqual(called, expected_tools)
        elif case.live:
            for name in expected_tools:
                self.assertIn(name, called, f"Gemini never called {name}")
            self.assertTrue(set(called) <= set(expected_tools) | set(case.may), f"unexpected tools: {called}")
        self.assertTrue(reply)
        # asked a question exactly when a tool was destructive AND allowed to run
        self.assertEqual(len(questions), 0 if case.confirm is None else 1)
        self.assertEqual(launched, case.opened)  # nothing launched unless whitelisted and confirmed
        if case.check and (not LIVE or case.live):
            self.assertTrue(case.check(), "database is not in the expected state")
        if LIVE:
            time.sleep(float(os.getenv("JARVIS_LIVE_DELAY", "7")))  # stay under the free-tier rate limit

    return run


for i, c in enumerate(CASES, 1):
    verdict = {None: "", True: "_yes", False: "_no"}[c.confirm]
    setattr(CommandTests, f"test_cmd_{i:02d}{verdict}", _make_test(i, c))
    getattr(CommandTests, f"test_cmd_{i:02d}{verdict}").__doc__ = c.say

if __name__ == "__main__":
    unittest.main()
