"""Local commands against Gemini in Live: the PC wins when your words fully match, never twice, and never for half a sentence."""
import asyncio
import os
import sys
import time
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_commands  # noqa: E402,F401  (fake SDK first)
from jarvis import sight, config, confirm, features, live, localcmd, localextra, stages, stopflag, windowcmd, winfocus  # noqa: E402

TYPES = NS(FunctionResponse=lambda **kw: NS(**kw))


class Player:
    def __init__(self):
        self.written, self.cleared = [], 0

    def write(self, pcm):
        self.written.append(pcm)

    def clear(self):
        self.cleared += 1

    def busy(self):
        return False


class Session:
    def __init__(self):
        self.responses = []

    async def send_tool_response(self, function_responses):
        self.responses += function_responses


class Race(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        self.addCleanup(stopflag.clear)
        self.t, self.done, self.said, self.tools_run = 100.0, [], [], []
        self.s = live.LiveSession(clock=lambda: self.t)
        self.c = live._Convo(lambda: self.t)
        self.p = self.s._player = Player()
        self.c.session = self.session = Session()
        commands = {"open notepad": "Opened Notepad.", "open youtube": "Opened YouTube.", "what time is it": "It is 12:00."}
        clean = lambda text: text.strip().lower().rstrip(".?!")  # noqa: E731
        self.s.local_matcher = lambda text: clean(text) in commands
        self.s.local_handler = lambda text: self.done.append(clean(text)) or commands[clean(text)]
        self.s.local_speak = self.said.append

        async def run_one(fc, req):
            self.tools_run.append(fc.name)
            return "ok"
        self.s._run_one = run_one

    def hear(self, words):
        content = NS(interrupted=False, turn_complete=False, input_transcription=NS(text=words), output_transcription=None, model_turn=None)
        asyncio.run(self.s._on_content(content, self.p, self.c, lambda *_: None))

    def gemini(self, text="", data=None, turn_complete=False):
        content = NS(interrupted=False, turn_complete=turn_complete, input_transcription=None,
                     output_transcription=NS(text=text) if text else None,
                     model_turn=NS(parts=[NS(inline_data=NS(data=data))]) if data else None)
        asyncio.run(self.s._on_content(content, self.p, self.c, lambda *_: None))

    def call(self, name="open_app", **args):
        """Makes the call and returns how long the code asked to wait, on the test's own clock: real time on a Windows
        runner rounds every short sleep up to 15.6 ms (four misses of 0.313 s against 0.3 s, 2 January)."""
        call = NS(function_calls=[NS(name=name, id="1", args=args)])
        real_sleep, waited = asyncio.sleep, []

        async def counted(seconds, *more):
            waited.append(seconds)
            return await real_sleep(seconds, *more)

        async def go():
            ticking = asyncio.create_task(tick())
            await self.s._on_tool_call(self.session, TYPES, call, self.c)
            ticking.cancel()
            # the PC's own line is spoken just after the call is answered: on a slow PC it was not said yet when we looked
            await asyncio.gather(*(asyncio.all_tasks() - {asyncio.current_task(), ticking}))

        async def tick():
            while True:
                await real_sleep(0.01)
                self.t += 0.05
        with mock.patch.object(asyncio, "sleep", counted):
            asyncio.run(go())
        return sum(waited)

    def test_tool_call_first_is_held_then_dropped(self):
        self.hear("Open Notepad.")
        self.gemini("On it.", b"\0\0" * 2400)
        self.call()
        self.assertEqual((self.done, self.tools_run), (["open notepad"], []))
        self.assertEqual(self.said, ["Opened Notepad."])
        self.assertEqual(self.session.responses[0].response["result"], live.ALREADY_DONE)
        self.assertEqual((self.p.written, self.p.cleared), ([], 0), "his 'On it.' is dropped before it starts: no half word")
        self.gemini("Notepad is open.", b"\0\0" * 2400)
        self.assertEqual(self.p.written, [], "nothing of Gemini's after it")
        self.gemini(turn_complete=True)
        self.call()  # a late call for the same words
        self.assertEqual((self.done, self.tools_run), (["open notepad"], []))

    def test_never_twice_after_a_late_scrap_of_transcript(self):
        self.hear("Open Notepad")
        self.call()
        self.hear(".")
        self.hear(" please")  # a second later is still the same request
        self.call()
        self.assertEqual((len(self.done), self.tools_run), (1, []))

    def test_new_words_give_gemini_its_turn_back(self):
        self.hear("Open Notepad")
        self.call()
        self.gemini(turn_complete=True)
        self.t += 3.0
        self.hear("tell me about Mars")
        self.call("web_search")
        self.assertEqual(self.tools_run, ["web_search"])

    def test_half_a_sentence_is_not_a_command(self):
        self.hear("Open YouTube")
        self.hear(" and search cats")
        self.assertLess(self.call("open_website"), 0.3, "no match: no added wait")
        self.assertEqual((self.done, self.tools_run), ([], ["open_website"]))

    def test_gemini_already_running_it_keeps_it(self):
        self.c.user_text = ""
        self.call("web_search")  # before any words
        self.hear("open notepad")
        self.t += 2.0
        self.s._local_due(self.c, self.p, self.t, print)
        self.assertEqual(self.done, [])

    def test_still_talking_waits(self):
        self.hear("open youtube")
        self.t += 0.6
        self.c.last_voice_at = self.t - 0.1
        self.s._local_due(self.c, self.p, self.t, lambda *_: None)
        self.assertEqual(self.done, [])

    def test_quiet_mic_need_not_wait_the_full_settle(self):
        self.c.last_voice_at = self.t
        self.hear("open notepad")
        self.t += 0.3
        self.c.last_voice_at = self.t - 0.6
        self.s._local_due(self.c, self.p, self.t, lambda *_: None)
        self.assertEqual(self.done, ["open notepad"])

    def test_the_time_already_being_said_is_left_alone(self):
        self.hear("what time is it")
        self.gemini("It is noon.", b"\0\0" * 2400)
        self.t += 1.0
        self.s._local_due(self.c, self.p, self.t, lambda *_: None)
        self.assertEqual((self.done, self.p.written, self.p.cleared), (["what time is it"], [], 0), "held, so never half said")

    def test_stages_are_written(self):
        path = config.DATA_DIR / stages.FILE
        path.unlink(missing_ok=True)
        self.c.last_voice_at = self.t
        self.hear("open notepad")
        self.t += 0.2
        self.call()
        stages.write(self.c.stage)
        row = path.read_text().split(",")
        self.assertEqual((row[1], len(row)), ("local", 6))
        self.assertNotIn("notepad", path.read_text(), "no words are stored")
        self.assertIn("worst 5%", stages.report())


class Matching(unittest.TestCase):
    def setUp(self):
        self.patch(sight, "foreground_title", lambda: "Analysis board • lichess.org - Google Chrome")
        self.patch(localcmd, "ENABLED", True)
        self.patch(localcmd.names, "installed", lambda: ["Notepad", "Spotify"])
        self.titles = [(1, "Untitled - Notepad"), (2, "Cats - YouTube - Google Chrome")]
        self.patch(winfocus, "windows", lambda: list(self.titles))
        self.addCleanup(lambda: (config.DATA_DIR / "features.json").unlink(missing_ok=True))

    def patch(self, *args):
        p = mock.patch.object(*args)
        p.start()
        self.addCleanup(p.stop)

    def test_full_matches_only(self):
        for words in ("Open Notepad.", "open youtube", "what time is it", "switch to Chrome", "minimise", "maximise Notepad",
                      "close window", "close Notepad", "new tab", "close tab", "play", "pause the music", "next song",
                      "type Hello there in Notepad.",):
            self.assertTrue(localcmd.matches(words), words)
        for words in ("open youtube and search cats", "open you", "open youtube and search", "close it", "close the deal",
                      "close youtube", "minimise that", "switch to light mode", "play me a song about cats", "tell me a joke"):
            self.assertFalse(localcmd.matches(words), words)

    def test_features_match_only_while_on(self):
        for name, words in (("control", "volume 30"), ("control", "lock the pc")):
            features.set_on(name, True)
            self.assertTrue(localcmd.matches(words), words)

    def test_matching_runs_nothing(self):
        with mock.patch.object(windowcmd, "shut") as shut, mock.patch.object(localextra, "send_keys") as keys, \
                mock.patch.object(confirm, "permission") as ask:
            for words in ("close window", "new tab", "close Notepad", "delete the logs"):
                localcmd.matches(words)
        self.assertEqual((shut.call_count, keys.call_count, ask.call_count), (0, 0, 0))

    def test_type_in_notepad_keeps_capitals_and_goes_through_the_guarded_tool(self):
        with mock.patch.object(localextra.pc, "pc_type_window", return_value="typed") as tool:
            localcmd.try_local("Type Hello World in Notepad.")
        tool.assert_called_once_with("Notepad", "Hello World")
        self.titles.pop(0)
        self.assertFalse(localcmd.matches("type hello in notepad"), "no Notepad open: the model opens one first")

    def test_clicking_by_name_is_never_a_full_match(self):
        with mock.patch.object(config, "PC_CONTROL", True):  # as on Windows
            for words in ("click save", "type hello in the search box", "type hello in notepad please now"):
                self.assertFalse(localcmd.matches(words), words)

    def test_closing_asks_only_when_there_is_unsaved_writing(self):
        tabs = mock.patch("jarvis.uia.tabs", return_value=["Untitled. Unmodified."])  # Windows lists its one tab as saved
        tabs.start()
        self.addCleanup(tabs.stop)
        with mock.patch.object(confirm, "permission", return_value=None) as ask, mock.patch.object(windowcmd, "shut", return_value=True) as shut:
            self.assertIn("Closed Notepad", str(localcmd.try_local("close Notepad")))  # no * in the title: nothing to lose
        self.assertEqual((ask.call_count, shut.call_count), (0, 1))
        self.titles[0] = (1, "*Untitled - Notepad")
        # WHY changed (Thato, 28 December): unsaved text is saved by itself, not asked about. Unreadable (as here) = not closed
        with mock.patch.object(confirm, "permission") as ask, mock.patch.object(windowcmd, "shut") as shut:
            self.assertIn("I did not close", str(localcmd.try_local("close Notepad")))
        self.assertEqual((ask.call_count, shut.call_count), (0, 0))
        with mock.patch("jarvis.keep.before_close", return_value=("saved", "I saved a copy.")), \
             mock.patch.object(windowcmd, "shut", return_value=True) as shut:
            self.assertIn("I saved a copy. Closed Notepad", str(localcmd.try_local("close Notepad")))
        shut.assert_called_once_with(1)

if __name__ == "__main__":
    unittest.main()
