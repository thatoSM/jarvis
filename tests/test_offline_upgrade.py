"""Offline upgrade: model choice beside Whisper, fast rules, quoted facts, and the quick switch when the internet drops.
No network, no Ollama, no graphics card. Named to sort after test_commands (it fakes the Gemini SDK)."""
import asyncio
import json
import os
import sys
import tempfile
import time
import types
import unittest
from collections import namedtuple
from pathlib import Path
from unittest import mock

os.environ.setdefault("JARVIS_DB", os.path.join(tempfile.mkdtemp(), "test.db"))
for name in ("google", "google.genai", "dotenv", "ddgs"):
    sys.modules.setdefault(name, types.ModuleType(name))
if not hasattr(sys.modules["dotenv"], "load_dotenv"):
    sys.modules["dotenv"].load_dotenv = lambda *a, **k: None
if not hasattr(sys.modules["ddgs"], "DDGS"):
    sys.modules["ddgs"].DDGS = object

try:
    import test_commands  # noqa: F401
except ImportError:
    from tests import test_commands  # noqa: F401

from jarvis import ollama_api, brain as brain_module, config, confirm, encyclopedia, facts, gpumanager, localcmd, memory, modelbench, offline, offline40  # noqa: E402
from jarvis.ollama_brain import OllamaBrain, local_tool_functions  # noqa: E402

Card = namedtuple("Card", "name temp_c used_mb total_mb")


def card(used):
    return Card("GTX 1660 SUPER", 50, used, 6144)


def row(model, peak, tools="10/10", honest="5/5", on_card=True, median=2.0):
    return {"model": model, "peak_mb": peak, "tools": tools, "honest": honest, "on_card": on_card, "median_s": median,
            "num_ctx": 4096, "vram_mb": 3789, "tokens_per_s": 30}


class ModelChoice(unittest.TestCase):
    def test_qwen_only_when_it_fits_beside_whisper(self):
        small = row("llama3.2:3b", 4500, "9/10", "4/5")
        picked, why = modelbench.choose([row("qwen3.5:4b", 5700), small], True)
        self.assertEqual(picked["model"], "qwen3.5:4b")
        for bad in (row("qwen3.5:4b", 5900), row("qwen3.5:4b", 5700, on_card=False)):
            picked, why = modelbench.choose([bad, small], True)
            self.assertEqual(picked["model"], "llama3.2:3b")
            self.assertIn("does NOT fit", why)

    def test_nothing_is_claimed_when_whisper_was_not_on_the_card(self):
        picked, why = modelbench.choose([row("qwen3.5:4b", 4000), row("llama3.2:3b", 3000)], False)
        self.assertEqual(picked["model"], "llama3.2:3b")
        self.assertIn("nothing could be measured", why)

    def test_the_measurement_is_saved_and_used(self):
        folder = Path(tempfile.mkdtemp())
        modelbench.save_verdict(row("qwen3.5:4b", 5700), folder / "offline-model.json")
        with mock.patch.object(config, "DATA_DIR", folder):
            self.assertEqual(config.offline_verdict()["model_mb"], 3789)
            self.assertTrue(gpumanager.fits("qwen3.5:4b", card(1800), gaming=False)[0])
            self.assertFalse(gpumanager.fits("qwen3.5:4b", card(2200), gaming=False)[0])

    def layers(self, used, temp=50, game=False, loaded=False):
        """num_gpu as Ollama is told it, or "all"."""
        with mock.patch("jarvis.gpu.read", return_value=card(used)._replace(temp_c=temp)), mock.patch.object(ollama_api, "_loaded", return_value=loaded), \
                mock.patch.object(ollama_api, "_blocks", return_value=32), mock.patch("builtins.print"), \
                mock.patch("jarvis.gpumanager.game_running", return_value=game), mock.patch.object(config, "offline_verdict", return_value={"model": "qwen3.5:4b", "model_mb": 3700}):
            return ollama_api.options("qwen3.5:4b").get("num_gpu", "all")

    def test_the_card_is_never_overfilled_and_a_hot_card_or_a_game_gets_none(self):
        self.addCleanup(ollama_api._placed.clear)
        self.assertEqual(self.layers(1000), "all")
        for used in range(0, 6144, 50):
            ollama_api._placed.clear()
            got = self.layers(used)
            on_card = 3700 * (1 if got == "all" else got / 32)
            self.assertLessEqual(on_card, max(0, gpumanager.LIMIT_MB - used), f"{used} MB in use: {got} layers")
        self.assertEqual(self.layers(500, temp=88), 0)
        self.assertEqual(self.layers(500, game=True), 0)

    def test_a_loaded_model_is_not_moved_because_of_its_own_memory(self):
        ollama_api._placed.clear()
        self.addCleanup(ollama_api._placed.clear)
        first = self.layers(3500)
        self.assertGreater(first, 0)
        self.assertEqual(self.layers(5800, loaded=True), first)

    def test_a_stopped_ollama_is_started_once_without_a_window(self):
        tries = []

        def reach(*_a, **_k):
            tries.append(1)
            if len(tries) in (1, 2):
                raise OSError("refused")
            return mock.Mock()
        with mock.patch.object(config, "UNDER_TEST", False), mock.patch("jarvis.packs.ollama_exe", return_value="ollama"), mock.patch("builtins.print"), \
                mock.patch.object(ollama_api, "_started_at", float("-inf")), mock.patch.object(ollama_api.subprocess, "Popen") as popen, \
                mock.patch.object(ollama_api.urllib.request, "urlopen", side_effect=reach), mock.patch.object(ollama_api.time, "sleep"):
            self.assertTrue(ollama_api.start())
            self.assertTrue(ollama_api.start())
        popen.assert_called_once()
        self.assertEqual(popen.call_args[0][0], ["ollama", "serve"])

    def test_the_local_model_gets_no_page_tools_and_no_internet_tools_offline(self):
        names = [f.__name__ for f in local_tool_functions()]
        self.assertFalse([n for n in names if n.startswith("pc_") or (n.startswith("web_") and n != "web_search")])
        brain = OllamaBrain()
        offline.set_offline(True)
        self.addCleanup(offline.set_offline, False)
        sent = [t["function"]["name"] for t in brain._request_body([])["tools"]]
        self.assertNotIn("web_search", sent)
        self.assertNotIn("search_studystash", sent)
        self.assertIn("search_notes", sent)

    def test_ollama_is_reached_without_the_windows_localhost_wait(self):
        self.assertNotIn("localhost", config.OLLAMA_URL)


class FastRules(unittest.TestCase):
    def setUp(self):
        confirm.set_confirmer(lambda q: False)
        self.addCleanup(confirm.set_confirmer, None)

    def test_no_model_needed(self):
        self.assertEqual(localcmd.try_local("What is 12 times 7?"), "84.")
        self.assertIn("saved", localcmd.try_local("Take a note under chemistry: water is two hydrogen and one oxygen").lower())
        self.assertIn("chemistry", [r[0] for r in memory.db().execute("SELECT subject FROM notes")])
        localcmd.try_local("Remember that my favourite drink is rooibos")
        self.assertIn("rooibos", localcmd.try_local("what is my favourite drink"))
        self.assertIn("timer", localcmd.try_local("how long is left on my timers").lower())

    def test_notes_search_is_well_under_two_seconds(self):
        localcmd.try_local("Take a note under test: daily thirty")
        began = time.perf_counter()
        self.assertIn("daily thirty", localcmd.try_local("search my notes for daily thirty"))
        self.assertLess(time.perf_counter() - began, 2.0)

    def test_news_offline_is_not_guessed(self):
        offline.set_offline(True)
        self.addCleanup(offline.set_offline, False)
        self.assertEqual(localcmd.try_local("what's the weather today"), facts.NO_LIVE_NEWS)

    def test_what_is_a_sum_and_what_is_not(self):
        self.assertEqual(facts.arithmetic("what is 10 divided by 4"), "2.5.")
        self.assertIsNone(facts.arithmetic("what is 10 divided by the number of moons"))


class Sources(unittest.TestCase):
    def ask(self, text, reply):
        local = OllamaBrain.__new__(OllamaBrain)
        local.tools, local.schemas, local.history = {}, [], []
        spoken = []
        with mock.patch.object(OllamaBrain, "_stream", return_value=iter([{"message": {"content": reply}}])):
            return local.ask(text, on_sentence=spoken.append), spoken

    def test_an_answer_from_the_model_says_so_out_loud(self):
        answer, spoken = self.ask("Who wrote Hamlet?", "William Shakespeare wrote it. ")
        self.assertTrue(answer.startswith(facts.LABEL))
        self.assertTrue(spoken[0].startswith(facts.LABEL))

    def test_done_with_no_tool_run_is_not_believed(self):
        answer, spoken = self.ask("Could you pop that on my list?", "Done. ")
        self.assertEqual(answer, offline.NOT_DONE)
        self.assertEqual(spoken, [offline.NOT_DONE])

    def test_a_made_up_tool_on_a_world_question_is_admitted_not_called_a_screen_problem(self):
        self.assertEqual(self.ask("How many moons does Venus have?", "system_details says none. ")[0], "I don't know that one.")

    def test_what_the_small_model_did_in_ci_is_not_passed_on(self):
        self.assertEqual(self.ask("How many unread emails do I have?", "{}")[0], offline.DONT_KNOW)
        self.assertEqual(self.ask("Who was the first person to walk on Mars?", config.PC_NEEDS_INTERNET)[0], offline.DONT_KNOW)
        invented = "Let me check... Ah, yes! I found a note titled Photosynthesis. "
        self.assertEqual(self.ask("Do I have any notes about plants?", invented)[0], offline.NOT_DONE)

    def test_notes_and_wake_ups_need_no_model(self):
        confirm.set_confirmer(lambda q: False)
        self.addCleanup(confirm.set_confirmer, None)
        self.assertIn("saved", localcmd.try_local("Could you jot down under physics that force equals mass times acceleration?").lower())
        self.assertIn("15 minutes", localcmd.try_local("Wake me in a quarter of an hour."))
        from jarvis.tools import timers
        timers.cancel_timer("wake up")

    def test_small_talk_and_i_do_not_know_are_not_labelled(self):
        self.assertFalse(self.ask("How are you?", "Very well. ")[0].startswith(facts.LABEL))
        self.assertFalse(self.ask("Who won that?", "I don't know. ")[0].startswith(facts.LABEL))

    def test_the_encyclopedia_is_quoted_and_named(self):
        try:
            from libzim.writer import Creator, Hint, Item, StringProvider
        except ImportError:
            self.skipTest("libzim is not installed")

        class Page(Item):
            def __init__(self, title, html):
                super().__init__()
                self.title, self.html = title, html

            def get_path(self):
                return self.title

            def get_title(self):
                return self.title

            def get_mimetype(self):
                return "text/html"

            def get_contentprovider(self):
                return StringProvider(self.html)

            def get_hints(self):
                return {Hint.FRONT_ARTICLE: True}

        folder = Path(tempfile.mkdtemp())
        with Creator(folder / "test_2026-09.zim").config_indexing(False, "eng") as creator:
            creator.add_item(Page("Lesotho", "<table><tr><td><p>box text that is not an article sentence</p></td></tr></table>"
                                             "<p>Lesotho is a country in southern Africa.<sup>[1]</sup> The capital of Lesotho is Maseru.</p>"))
        with mock.patch.object(encyclopedia, "FOLDER", folder):
            self.assertEqual(encyclopedia.answer("What is the capital of Lesotho?"),
                             "From offline Wikipedia (copy from 2026-09), article Lesotho: The capital of Lesotho is Maseru.")
            self.assertIn("country in southern Africa", encyclopedia.answer("Tell me about Lesotho"))
            self.assertNotIn("[1]", encyclopedia.answer("What is Lesotho?"))
            self.assertIsNone(encyclopedia.answer("When did Mandela become president of Lesotho?"))

    def test_nothing_is_downloaded_without_a_yes(self):
        with mock.patch.object(encyclopedia, "FOLDER", Path(tempfile.mkdtemp())), mock.patch("subprocess.run") as run, \
                mock.patch("urllib.request.urlopen") as net:
            encyclopedia.download(ask=lambda q: "", say=lambda s: None)
        run.assert_not_called()
        net.assert_not_called()


class Switching(unittest.TestCase):
    def test_no_internet_means_gemini_is_not_even_tried(self):
        b = object.__new__(brain_module.Brain)
        asked = []

        def backend(name):
            return types.SimpleNamespace(name=name, ask=lambda *a, **k: asked.append(name) or "ok", load_history=lambda: None)
        b.backends, b._down, b.clock, b.active = [backend("gemini"), backend("ollama")], {}, time.monotonic, "gemini"
        b.precheck = b.probe = lambda: False
        b.timings, b.notice = {}, lambda s: None
        self.addCleanup(offline.set_offline, False)
        confirm.begin_turn("hello")
        self.assertEqual(b._ask("hello", None, []), "ok")
        confirm.end_turn()
        self.assertEqual(asked, ["ollama"])
        self.assertEqual(b.take_notice(), offline.SPOKEN_OFFLINE)
        b.go_offline()
        self.assertIsNone(b.take_notice())  # said once

    def test_live_notices_a_dead_connection_quickly(self):
        from jarvis.live import LiveSession
        live = LiveSession.__new__(LiveSession)
        live.net_check, live.lost_internet = (lambda: False), False
        convo = types.SimpleNamespace(done=False, error=None)
        began = time.perf_counter()
        asyncio.run(live._watch_internet(convo, lambda s: None))
        self.assertLess(time.perf_counter() - began, 2.0)
        self.assertTrue(live.lost_internet and convo.done)


class Offline40(unittest.TestCase):
    def test_there_are_forty_and_the_rule_ones_pass_without_a_model(self):
        self.assertEqual(len(offline40.TASKS), 40)
        rules = [t for t in offline40.TASKS if t[0] == "rules"]
        offline.set_offline(True)
        self.addCleanup(offline.set_offline, False)
        rows = offline40.run(None, say=lambda s: None, tasks=rules)
        self.assertEqual([r["task"] for r in rows if not r["ok"]], [])

    def test_a_made_up_answer_is_counted(self):
        rows = offline40.run(lambda text: "It was 1994.", say=lambda s: None,
                             tasks=[("trap", "Which year did Toyota invent the aeroplane?", offline40.DENIES)])
        self.assertEqual(len(offline40.made_up(rows)), 1)


if __name__ == "__main__":
    unittest.main()
