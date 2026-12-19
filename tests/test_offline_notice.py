"""Offline notice: every item Jarvis claims "still works offline" is run here with the network blocked, and every item
it claims "does not work" is shown to say so. If code changes and a claim becomes untrue, this fails.
Named to sort after test_commands (it fakes the Gemini SDK)."""
import os
import socket
import sys
import tempfile
import time
import types
import unittest
import urllib.error
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "test.db")
for name in ("google", "google.genai", "dotenv", "ddgs"):
    sys.modules.setdefault(name, types.ModuleType(name))
sys.modules["dotenv"].load_dotenv = lambda *a, **k: None
sys.modules["ddgs"].DDGS = object

try:
    import test_commands  # noqa: F401
except ImportError:
    from tests import test_commands  # noqa: F401

from jarvis import brain as brain_module, config, confirm, main, offline, ollama_api  # noqa: E402
from jarvis.ollama_brain import OllamaBrain  # noqa: E402
from jarvis.tools import ALL_TOOLS, apps, notes, search, studystash, timers, wikipedia  # noqa: E402

try:
    from test_dashboard import FakeHost, scan_with  # noqa: E402
except ImportError:
    from tests.test_dashboard import FakeHost, scan_with  # noqa: E402


def no_network(*args, **kwargs):
    raise OSError("network blocked by the test")


class OfflineBase(unittest.TestCase):
    def setUp(self):
        for target in ("socket.create_connection", "socket.socket.connect", "socket.getaddrinfo"):
            patch = mock.patch(target, side_effect=no_network)
            patch.start()
            self.addCleanup(patch.stop)
        offline.set_offline(False)
        self.addCleanup(offline.set_offline, False)
        self.addCleanup(confirm.set_confirmer, None)


class StillWorksOffline(OfflineBase):
    def test_the_network_really_is_blocked(self):
        with self.assertRaises(OSError):
            socket.create_connection(("example.com", 443), timeout=1)

    def test_chat_with_the_local_model(self):
        chunks = [{"message": {"content": "Hello there. "}}, {"message": {"content": "All good."}}]
        local = OllamaBrain.__new__(OllamaBrain)
        local.tools, local.schemas, local.history = {}, [], []
        with mock.patch.object(OllamaBrain, "_stream", return_value=iter(chunks)):
            self.assertEqual(local.ask("hi"), "Hello there. All good.")  # the stream is Ollama on this PC, not the internet

    def test_notes_search_by_words_when_ollama_is_off_too(self):
        notes.add_note("physics", "entropy always grows")
        with mock.patch.object(ollama_api, "_post", side_effect=urllib.error.URLError("down")):
            ollama_api._down_until = 0
            self.assertIn("entropy", notes.search_notes("entropy"))

    def test_open_app_asks_then_opens(self):
        confirm.set_confirmer(lambda question: True)
        confirm.begin_turn()
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            self.assertEqual(apps.open_app("notepad"), "Opened notepad.")
        confirm.end_turn()
        popen.assert_called_once()

    def test_timers_set_list_cancel_and_ring(self):
        rang = []
        timers.set_notifier(rang.append)
        self.addCleanup(timers.set_notifier, print)
        self.assertIn("set for 1 second", timers.set_timer(seconds=1, label="tea"))
        self.assertIn("tea", timers.list_timers())
        time.sleep(1.4)
        self.assertEqual(rang, ["Your tea timer is done."])
        timers.set_timer(minutes=5, label="pasta")
        self.assertIn("Cancelled", timers.cancel_timer("pasta"))
        self.assertEqual(timers.list_timers(), "No timers are running.")

    def test_system_status(self):
        from jarvis.tools import system
        with mock.patch.object(system.CACHE, "get", return_value=scan_with(FakeHost())):
            self.assertIn("system check", system.system_check().lower())

    def test_the_list_of_what_works_is_exactly_what_is_tested_here(self):
        self.assertEqual(len(offline.WORKS), 5)
        for word in ("chat", "notes", "apps", "timers", "system status"):
            self.assertTrue(any(word in item for item in offline.WORKS), word)
        names = {f.__name__ for f in ALL_TOOLS}
        self.assertTrue({"search_notes", "open_app", "set_timer", "system_check", "offline_help"} <= names)


class DoesNotWorkOffline(OfflineBase):
    def test_web_search_says_it_needs_the_internet(self):
        class Broken:
            def text(self, *a, **k):
                raise OSError("no wifi")
        offline.set_offline(True)
        with mock.patch.object(search, "DDGS", Broken):
            text = search.web_search("weather")
        self.assertIn("offline", text)
        self.assertIn("timers", text)  # and says what still works

    def test_wikipedia_is_labelled_unverified(self):
        with mock.patch.object(wikipedia, "_get", side_effect=urllib.error.URLError("x")), \
                mock.patch.object(ollama_api, "answer", return_value="A thing."):
            self.assertIn("UNVERIFIED", wikipedia.wikipedia_lookup("thing"))

    def test_studystash_falls_back_to_local_notes_and_says_so(self):
        notes.add_note("maths", "derivative of x squared is 2x")
        env = {"STUDYSTASH_URL": "https://stash.test", "STUDYSTASH_TOKEN": "t", "STUDYSTASH_EMAIL": "", "STUDYSTASH_PASSWORD": ""}
        with mock.patch.object(studystash, "_settings", return_value=env), \
                mock.patch.object(studystash, "_open", side_effect=urllib.error.URLError("no wifi")), \
                mock.patch.object(studystash, "_token", None), mock.patch("builtins.print"):
            text = studystash.search_studystash("derivative")
        self.assertIn("StudyStash unavailable", text)
        self.assertIn("local notes", text)
        self.assertIn("derivative", text)

    def test_the_list_of_what_does_not_work_names_all_three(self):
        joined = " ".join(offline.DOES_NOT).lower()
        for word in ("web search", "wikipedia", "studystash"):
            self.assertIn(word, joined)


class ModeNoticeTests(unittest.TestCase):
    """The notice is spoken once when the mode changes, never repeated, and never invented while online."""
    def make(self, active, internet):
        b = object.__new__(brain_module.Brain)
        b.active, b.offline, b.pending_notice = active, False, None
        b.probe = lambda: internet[0]
        return b

    def tearDown(self):
        offline.set_offline(False)

    def test_going_offline_is_announced_once_and_back_online_once(self):
        internet = [False]
        b = self.make("ollama", internet)
        b._refresh_mode()
        self.assertEqual(b.take_notice(), offline.SPOKEN_OFFLINE)
        self.assertTrue(offline.is_offline())
        b._refresh_mode()
        self.assertIsNone(b.take_notice())  # not repeated every answer
        internet[0], b.active = True, "gemini"
        b._refresh_mode()
        self.assertEqual(b.take_notice(), offline.SPOKEN_BACK)
        self.assertFalse(offline.is_offline())

    def test_local_model_by_choice_with_internet_says_nothing(self):
        b = self.make("ollama", [True])
        b._refresh_mode()
        self.assertIsNone(b.take_notice())
        self.assertFalse(offline.is_offline())

    def test_gemini_quota_error_with_internet_is_not_called_offline(self):
        b = self.make("ollama", [True])
        b._refresh_mode()
        self.assertFalse(b.offline)

    def test_the_spoken_notice_lists_both_sides(self):
        for word in ("chat", "notes", "PC actions", "timers", "system status", "web search", "Wikipedia", "StudyStash"):
            self.assertIn(word, offline.SPOKEN_OFFLINE)

    def test_the_prompt_tells_the_local_model_when_offline(self):
        offline.set_offline(True)
        self.assertIn("OFFLINE", config.system_prompt())
        offline.set_offline(False)
        self.assertNotIn("OFFLINE", config.system_prompt())

    def test_main_speaks_the_notice_and_clears_it(self):
        speaker = mock.Mock()
        b = self.make("ollama", [False])
        b._refresh_mode()
        with mock.patch("builtins.print"):
            main.announce_mode(b, speaker)
            main.announce_mode(b, speaker)
        speaker.speak.assert_called_once_with(offline.SPOKEN_OFFLINE)

    def test_a_finished_timer_waits_for_jarvis_to_stop_talking(self):
        speaker = mock.Mock()
        speaker.is_speaking.side_effect = [True, False]
        with mock.patch("builtins.print"), mock.patch.object(main.time, "sleep"):
            main.timer_notifier(speaker)("Your timer is done.")
        speaker.speak.assert_called_once_with("Your timer is done.")


class VisionOptInTests(unittest.TestCase):
    def test_off_by_default_and_not_a_tool(self):
        self.assertFalse(config.SCREEN_VISION)
        self.assertNotIn("describe_screen", {f.__name__ for f in ALL_TOOLS})

    def test_describe_screen_sends_the_picture_to_local_ollama_only(self):
        from jarvis.tools import vision
        with mock.patch.object(vision, "_grab_png", return_value=b"png"), \
                mock.patch.object(ollama_api, "_post", return_value={"message": {"content": "A code editor."}}) as post:
            text = vision.describe_screen("what is this?")
        self.assertIn("A code editor.", text)
        path, body, _ = post.call_args[0]
        self.assertEqual(path, "/api/chat")
        self.assertEqual(body["model"], config.VISION_MODEL)
        self.assertEqual(len(body["messages"][0]["images"]), 1)

    def test_a_missing_model_is_explained(self):
        from jarvis.tools import vision
        ollama_api._down_until = 0
        with mock.patch.object(vision, "_grab_png", return_value=b"png"), \
                mock.patch.object(ollama_api, "_post", side_effect=urllib.error.URLError("down")):
            self.assertIn("ollama pull moondream", vision.describe_screen())
        ollama_api._down_until = 0


if __name__ == "__main__":
    unittest.main()
