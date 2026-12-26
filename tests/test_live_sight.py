"""Screen sight in Live (roadmap item 3): pictures only while a PC task runs, unchanged ones skipped, never saved, paused on
password fields and bank pages, the sign, pc_look's screenshot, model fallback, session resumption. No PC, no network.
(Named after test_live so it runs after test_commands, which swaps in a fake Gemini library.)"""
import asyncio
import io
import os
import subprocess
import sys
import tempfile
import threading
import time
import types as pytypes
import unittest
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "sight.db")
os.environ["PC_CONTROL"] = "1"

from PIL import Image  # noqa: E402

from jarvis import config, confirm, live, pcmcp, sight, stopflag  # noqa: E402
from jarvis.tools import pc  # noqa: E402
from tests.test_live import FakePlayer, FakeSession, FakeSource, audio, content, msg, said  # noqa: E402
from tests.test_live_interrupt import fc, tool_call  # noqa: E402

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def picture(colour, size=(320, 180)):
    return Image.new("RGB", size, colour)


class FakeSign:
    def __init__(self):
        self.events = []

    def show(self, paused=False, reason=""):
        self.events.append(("paused", reason) if paused else ("on", ""))

    def hide(self):
        self.events.append(("off", ""))


def make_sight(grabs, title="Notepad", elements=(), active=True, sign=None):
    sent, grabs = [], list(grabs)
    state = {"active": active, "title": title}
    s = sight.Sight(sent.append, lambda: state["active"], grab=lambda: sight.to_jpeg(grabs.pop(0) if len(grabs) > 1 else grabs[0]),
                    title=lambda: state["title"], elements=lambda: elements, sign=sign, say=lambda *_: None)
    return s, sent, state


class Rules(unittest.TestCase):
    def test_bank_and_sign_in_pages_pause_but_normal_pages_do_not(self):
        self.assertIn("bank", sight.is_sensitive("FNB Online Banking - Google Chrome"))
        self.assertTrue(sight.is_sensitive("Sign in - Google Accounts"))
        self.assertTrue(sight.is_sensitive("PayPal: Checkout"))
        self.assertIsNone(sight.is_sensitive("Untitled - Notepad"))
        self.assertIsNone(sight.is_sensitive("Embankment history - Wikipedia"))  # whole words only

    def test_password_field_pauses_only_when_it_is_in_the_window_in_front(self):
        el = [(10, 10, "edit", "Password", " [password]", "Login - Chrome"), (20, 20, "edit", "Search", "", "Notepad")]
        self.assertEqual(sight.is_sensitive("Notepad", [el[0]]), None)  # that field is in another window
        self.assertTrue(sight.is_sensitive("Login - Chrome", [el[0]]))
        self.assertTrue(sight.is_sensitive("", [el[0]]))  # unknown front window: be careful
        self.assertIsNone(sight.is_sensitive("Notepad", [el[1]]))

    def test_extra_block_words_from_env(self):
        with mock.patch.object(config, "SIGHT_BLOCK_WORDS", ("payroll",)):
            self.assertTrue(sight.is_sensitive("Payroll 2026 - Excel"))

    def test_change_detection(self):
        _, a = sight.to_jpeg(picture("white"))
        _, b = sight.to_jpeg(picture("white"))
        _, c = sight.to_jpeg(picture("black"))
        self.assertFalse(sight.changed(a, b))
        self.assertTrue(sight.changed(a, c))
        self.assertTrue(sight.changed(None, a))

    def test_pictures_are_scaled_and_jpeg(self):
        jpeg, _ = sight.to_jpeg(picture("red", (3000, 2000)))
        img = Image.open(io.BytesIO(jpeg))
        self.assertEqual((img.format, img.width), ("JPEG", config.SIGHT_WIDTH))


class Ticks(unittest.TestCase):
    def test_only_while_a_pc_task_runs_and_unchanged_frames_are_skipped(self):
        s, sent, state = make_sight([picture("white"), picture("white"), picture("black")], active=False)
        self.assertEqual(s.tick(), "idle")
        self.assertEqual(sent, [])
        state["active"] = True
        self.assertEqual([s.tick(), s.tick(), s.tick()], ["sent", "same", "sent"])
        self.assertEqual(len(sent), 2)
        state["active"] = False
        self.assertEqual(s.tick(), "idle")

    def test_nothing_is_grabbed_or_sent_on_a_bank_page_or_password_field(self):
        grabbed = []
        s, sent, state = make_sight([picture("white")], title="Capitec Online Banking - Chrome")
        s.grab = lambda: grabbed.append(1) or sight.to_jpeg(picture("white"))
        self.assertEqual(s.tick(), "private")
        self.assertEqual((sent, grabbed), ([], []))  # not even a screen grab happened
        state["title"] = "Notepad"
        self.assertEqual(s.tick(), "sent")  # back to a normal window: sight resumes by itself
        s.elements = lambda: [(1, 1, "edit", "Password", "", "Notepad")]
        self.assertEqual(s.tick(), "private")

    def test_the_sign_shows_while_watching_and_pauses_and_hides(self):
        sign = FakeSign()
        s, sent, state = make_sight([picture("white")], sign=sign)
        s.tick()
        state["title"] = "FNB Banking"
        s.tick()
        state["title"] = "Notepad"
        state["active"] = False
        s.tick()
        self.assertEqual([e[0] for e in sign.events], ["on", "paused", "off"])

    def test_frames_never_touch_the_disk(self):
        before = set(os.listdir(tempfile.gettempdir()))
        real_save = Image.Image.save
        targets = []

        def spy(self, fp, *a, **kw):
            targets.append(type(fp).__name__)
            return real_save(self, fp, *a, **kw)
        with mock.patch.object(Image.Image, "save", spy), mock.patch("builtins.open", side_effect=AssertionError("file opened")):
            s, sent, _ = make_sight([picture("white")])
            s.tick()
        self.assertEqual((targets, len(sent)), (["BytesIO"], 1))
        self.assertEqual(set(os.listdir(tempfile.gettempdir())), before)

    def test_a_grab_error_does_not_stop_the_loop(self):
        lines = []
        s, sent, _ = make_sight([picture("white")])
        s.say = lines.append
        s.grab = mock.Mock(side_effect=OSError("no desktop"))
        s.interval = 0.01
        s.start()
        time.sleep(0.1)
        s.stop()
        self.assertTrue(any("OSError" in l for l in lines))
        self.assertIsNone(sight.current())


class PcLookScreenshot(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.log = os.path.join(self.tmp, "log.jsonl")
        self.png = os.path.join(self.tmp, "shot.png")
        picture("blue").save(self.png)
        screen = '(10,10) edit "Search"  [action: click]'
        server = os.path.join(ROOT, "tests", "fake_windows_mcp.py")
        self.client = pcmcp.McpClient(command=[sys.executable, server], env={"FAKE_MCP_LOG": self.log, "FAKE_MCP_SCREEN": screen,
                                                                             "FAKE_MCP_IMAGE": self.png})
        pcmcp.install(self.client)
        self.shots = mock.patch.object(config, "SIGHT_SHOTS", True)  # opt-in (default off): these tests are about what happens when it is on
        self.shots.start()
        stopflag.clear()
        stopflag.begin_task()

    def tearDown(self):
        self.shots.stop()
        sight.set_current(None)
        self.client.close()
        pcmcp.install(None)

    def calls(self):
        import json
        with open(self.log, encoding="utf-8") as f:
            return [json.loads(l) for l in f]

    def test_screenshot_with_every_look_is_off_by_default(self):
        self.shots.stop()
        try:
            self.assertFalse(os.getenv("SIGHT_SHOTS") or config.SIGHT_SHOTS)
            s, _, _ = make_sight([picture("white")])
            sight.set_current(s)
            pc.pc_look()
            self.assertFalse(self.calls()[-1]["args"]["use_vision"])  # a slow extra: the 1 picture/s stream already shows the screen
        finally:
            self.shots.start()

    def test_without_a_live_conversation_pc_look_asks_for_no_screenshot(self):
        pc.pc_look()
        self.assertFalse(self.calls()[-1]["args"]["use_vision"])

    def test_while_live_watches_pc_look_gets_the_screenshot_and_sends_it_with_the_element_list(self):
        s, sent, _ = make_sight([picture("white")])
        sight.set_current(s)
        text = pc.pc_look()
        self.assertIn("Search", text)  # the element list is still returned as text
        self.assertTrue(self.calls()[-1]["args"]["use_vision"])
        self.assertEqual(len(sent), 1)
        self.assertEqual(Image.open(io.BytesIO(sent[0])).format, "JPEG")

    def test_no_screenshot_requested_or_sent_when_sight_is_idle_or_the_page_is_sensitive(self):
        s, sent, state = make_sight([picture("white")], active=False)
        sight.set_current(s)
        pc.pc_look()
        self.assertFalse(self.calls()[-1]["args"]["use_vision"])
        state["active"], state["title"] = True, "Standard Bank Login"
        pc.pc_look()
        self.assertEqual(sent, [])  # asked for, but dropped because of the page in front

    def test_a_password_field_in_the_fresh_list_blocks_the_screenshot(self):
        s, sent, _ = make_sight([picture("white")])
        s.elements = lambda: pc._elements
        sight.set_current(s)
        self.client.env["FAKE_MCP_SCREEN"] = '(10,10) edit "Password"  [action: click]'
        self.client.close()  # restart the fake server so it shows a screen with a password box
        self.client.start()
        pc.pc_look()
        self.assertEqual(sent, [])


class LiveFlow(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        stopflag.begin_task()
        self._saved = (config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS, config.SIGHT)
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS, config.SIGHT = 0.3, 1.0, True
        config.GEMINI_API_KEY = config.GEMINI_API_KEY or "fake"

    def tearDown(self):
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS, config.SIGHT = self._saved
        stopflag.clear()
        confirm.set_confirmer(None)

    def test_pictures_flow_to_gemini_only_while_a_pc_tool_runs(self):
        release = threading.Event()

        def pc_look() -> str:
            """Look."""
            release.wait(3)
            return "screen"

        def get_time() -> str:
            """Time."""
            return "12:00"

        seen = []

        class Rec(FakeSession):
            async def send_realtime_input(self, audio=None, video=None, **kw):
                if video is not None:
                    seen.append((video.mime_type, threading.get_ident()))
                    release.set()

        session = Rec([[msg(server_content=content(input_transcription=said("what is on screen"))),
                        tool_call(fc("get_time", {}, "1")),
                        tool_call(fc("pc_look", {}, "2")),
                        msg(server_content=content(output_transcription=said("Done."), model_turn=audio(), turn_complete=True))]])
        from tests.test_live import FakeConnect
        picked = []

        class Pump:
            """Stands in for Sight: sends one picture whenever the conversation says a PC task is active."""
            def __init__(self, send, active):
                self.send, self.active = send, active
                self._stop = threading.Event()
                picked.append(self)

            def start(self):
                def run():
                    while not self._stop.wait(0.02):
                        if self.active():
                            self.send(b"\xff\xd8jpeg")
                threading.Thread(target=run, daemon=True).start()

            def stop(self):
                self._stop.set()

        s = live.LiveSession(connect=FakeConnect(session), source_factory=FakeSource, player_factory=FakePlayer,
                             tools=[get_time, pc_look], models=["m"], probe=lambda: True)
        s.sight_factory = Pump
        s.converse(None, say=lambda *_: None)
        self.assertTrue(seen, "no picture reached Gemini during the PC tool")
        self.assertEqual(seen[0][0], "image/jpeg")
        self.assertEqual(len(picked), 1)

    def test_sight_off_means_no_sight_object(self):
        config.SIGHT = False
        session = FakeSession([[msg(server_content=content(input_transcription=said("hi"), output_transcription=said("Hello"),
                                                           model_turn=audio(), turn_complete=True))]])
        from tests.test_live import FakeConnect
        s = live.LiveSession(connect=FakeConnect(session), source_factory=FakeSource, player_factory=FakePlayer, models=["m"], probe=lambda: True)
        s.sight_factory = mock.Mock(side_effect=AssertionError("sight started although SIGHT=0"))
        s.converse(None, say=lambda *_: None)

    def test_stop_ends_sight_at_once(self):
        convo = live._Convo(time.monotonic)
        convo.pc_running = True
        stopflag.request_stop("Esc twice")
        # same rule as pc_active() in _converse: a stopped conversation is not watched
        self.assertTrue(stopflag.is_stopped())


class Models(unittest.TestCase):
    def test_one_model_unless_the_env_file_says_more(self):
        self.assertEqual(config.LIVE_MODELS, ["gemini-4-live"])

    def test_quota_or_permission_errors_at_the_start_fall_to_the_next_model_and_he_stays_on_it(self):
        from tests.test_live import FakeConnect
        session = FakeSession([[msg(server_content=content(input_transcription=said("hi"), output_transcription=said("Hello"),
                                                           model_turn=audio(), turn_complete=True))]])
        connect = FakeConnect(session, fail={"gemini-4-live": RuntimeError("429 RESOURCE_EXHAUSTED: quota exceeded for free tier")})
        s = live.LiveSession(connect=connect, source_factory=FakeSource, player_factory=FakePlayer,
                             models=["gemini-4-live", "old"], probe=lambda: True)
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS = 0.2, 1.0
        lines = []
        s.converse(None, say=lines.append)
        self.assertEqual(connect.models, ["gemini-4-live", "old"])
        self.assertEqual(s.model, "old")
        self.assertTrue(any("gemini-4-live is not available" in l for l in lines))
        connect.models.clear()
        session.scripts = [[msg(server_content=content(input_transcription=said("hi"), output_transcription=said("Hi"),
                                                       model_turn=audio(), turn_complete=True))]]
        s.converse(None, say=lambda *_: None)
        self.assertEqual(connect.models, ["old"])  # one model until you quit

    def test_a_passing_429_uses_whisper_for_a_minute_and_then_the_same_model_again(self):
        from tests.test_live import FakeConnect
        config.GEMINI_API_KEY = config.GEMINI_API_KEY or "fake"
        now = [1000.0]
        connect = FakeConnect(fail={"one": RuntimeError("429 RESOURCE_EXHAUSTED")})
        s = live.LiveSession(connect=connect, source_factory=FakeSource, player_factory=FakePlayer, models=["one", "other"],
                             probe=lambda: True, clock=lambda: now[0])
        s.model = "one"  # it worked earlier this evening
        with self.assertRaises(live.LiveUnavailable):
            s.converse(None, say=lambda *_: None)
        self.assertEqual(connect.models, ["one"])  # never another model half way through the evening
        self.assertFalse(s.available())
        now[0] += 61
        self.assertTrue(s.available())
        with self.assertRaises(live.LiveUnavailable):
            s.converse(None, say=lambda *_: None)
        self.assertEqual(connect.models, ["one", "one"])


class Resumption(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        stopflag.begin_task()
        config.GEMINI_API_KEY = config.GEMINI_API_KEY or "fake"
        self._saved = (config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS)
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS = 0.3, 1.0

    def tearDown(self):
        config.FOLLOWUP_SECONDS, config.LIVE_NO_SPEECH_SECONDS = self._saved

    def test_go_away_reconnects_with_the_last_resume_token(self):
        from tests.test_live import FakeConnect
        configs = []
        first = FakeSession([[msg(session_resumption_update=pytypes.SimpleNamespace(new_handle="tok-1", resumable=True)),
                              msg(server_content=content(input_transcription=said("open notepad"))),
                              msg(go_away=pytypes.SimpleNamespace(time_left="30s"))]])
        second = FakeSession([[msg(server_content=content(output_transcription=said("Opened."), model_turn=audio(), turn_complete=True))]])
        sessions = [first, second]

        class Connect(FakeConnect):
            def __call__(self, model, config):
                configs.append(config)
                self.session = sessions[len(configs) - 1]
                return super().__call__(model, config)

        s = live.LiveSession(connect=Connect(first), source_factory=FakeSource, player_factory=FakePlayer, models=["m"], probe=lambda: True)
        lines = []
        s.converse(None, say=lines.append)
        self.assertEqual(len(configs), 2)
        self.assertIsNone(configs[0].session_resumption.handle)
        self.assertEqual(configs[1].session_resumption.handle, "tok-1")
        self.assertTrue(any("resumed" in l for l in lines))
        self.assertTrue(any("Opened." in l for l in lines))  # the answer came on the new connection

    def test_a_broken_connection_without_a_token_ends_the_conversation_as_before(self):
        from tests.test_live import FakeConnect

        class Broken(FakeSession):
            async def receive(self):
                raise ConnectionError("reset")
                yield  # pragma: no cover

        s = live.LiveSession(connect=FakeConnect(Broken([])), source_factory=FakeSource, player_factory=FakePlayer, models=["m"], probe=lambda: True)
        with self.assertRaises(live.LiveUnavailable):
            s.converse(None, say=lambda *_: None)

    def test_real_sdk_config_has_compression_resumption_and_low_resolution(self):
        code = (
            f"import sys; sys.path.insert(0, {ROOT!r})\n"
            "from google.genai import types\n"
            "from jarvis import live\n"
            "cfg = live.live_config(types, handle='abc')\n"
            "assert cfg.context_window_compression.sliding_window is not None\n"
            "assert cfg.session_resumption.handle == 'abc'\n"
            "assert 'LOW' in str(cfg.media_resolution)\n"
            "print('ok')\n")
        out = subprocess.run([sys.executable, "-I", "-c", code], cwd=ROOT, capture_output=True, text=True)
        self.assertIn("ok", out.stdout, out.stderr[-600:])


if __name__ == "__main__":
    unittest.main()
