"""Replays of the real PC log of 22 Dec, 11:30, 11:53-11:55 and 12:02, with the same words and the same timing: "On it."
finishes the turn while the tool is still running, and every result handed back makes Gemini answer again."""
import asyncio
import os
import tempfile
import types as pytypes
import unittest
from unittest import mock

os.environ["JARVIS_DB"] = os.path.join(tempfile.mkdtemp(), "log1153.db")
os.environ["PC_CONTROL"] = "1"

from jarvis import config, confirm, live, names, overlay, stopflag, uia
from jarvis.tools import apps, pc
from tests.test_live import FakeConnect, FakePlayer, FakeSource, FakeTypes, content, msg, said

live.LiveSession._types = lambda self: FakeTypes()


def voice(mark):
    return pytypes.SimpleNamespace(parts=[pytypes.SimpleNamespace(inline_data=pytypes.SimpleNamespace(data=bytes([mark, 0]) * 40))])


def speaks(mark, text):
    return msg(server_content=content(model_turn=voice(mark), output_transcription=said(text), turn_complete=True))


class Gemini:
    """You speak; he says "On it." and ends the turn; then the tool calls arrive. Each tool response gets a spoken answer."""

    def __init__(self, words, calls, answer):
        self.queue, self.answer, self.responses = asyncio.Queue(), answer, []
        first = [msg(server_content=content(input_transcription=said(words))), speaks(1, "On it.")]
        first += [msg(tool_call=pytypes.SimpleNamespace(function_calls=[pytypes.SimpleNamespace(name=n, args=a, id=str(i))]))
                  for i, (n, a) in enumerate(calls)]
        for m in first:
            self.queue.put_nowait(m)

    async def send_realtime_input(self, **kw):
        pass

    async def send_tool_response(self, function_responses):
        self.responses.append([r.response["result"] for r in function_responses])
        if self.answer:  # "" = Google says nothing at all
            self.queue.put_nowait(speaks(1 + len(self.responses) * 10, self.answer))

    async def receive(self):
        while True:
            m = await self.queue.get()
            yield m
            if m.server_content is not None and m.server_content.turn_complete:
                return


class FakePC:
    """A screen: one window, some elements, browser tabs, and what was done to it."""

    def __init__(self, window, elements=(), tabs=()):
        self.window, self.elements, self.tabs, self.active, self.done = window, list(elements), list(tabs), 0, []

    def title(self):
        return f"{self.tabs[self.active]} - Google Chrome" if self.tabs else self.window

    def read(self, dom=False, cap=0):
        pc._elements = [(100 + 100 * i, 40, "tab item", t, "", self.title()) for i, t in enumerate(self.tabs)]
        pc._elements += [(x, y, kind, name, "", self.window) for x, y, kind, name in self.elements]
        return "screen"

    def select(self, handle, index):
        self.active = index
        return True

    def call(self, name, args, timeout=None):
        if (stopped := stopflag.refusal()) is not None:
            return stopped
        if name in pc._ACTIONS and overlay.show_me_on():
            return pc._point_instead(name, args)
        self.done.append((name, args))
        if name == "Click" and args["loc"][1] == 40 and self.tabs:
            self.active = (args["loc"][0] - 100) // 100
        if name == "Shortcut" and args["shortcut"] == "ctrl+w" and self.tabs:
            del self.tabs[self.active]
            self.active = max(0, min(self.active, len(self.tabs) - 1))
        return "done"


class LogReplay(unittest.TestCase):
    def setUp(self):
        for name, value in (("FOLLOWUP_SECONDS", 0.4), ("LIVE_NO_SPEECH_SECONDS", 1.0), ("PC_STATE_IN_REPLY", False),
                            ("PC_PICTURE_VERIFY", False), ("GEMINI_API_KEY", config.GEMINI_API_KEY or "fake")):
            self.patch(config, name, value)
        stopflag.clear()
        self.asked = []
        confirm.set_confirmer(lambda q: self.asked.append(q) or True)
        confirm.end_turn()
        self.addCleanup(confirm.set_confirmer, None)
        self.addCleanup(pc.forget_screen)

    def patch(self, obj, name, value):
        patcher = mock.patch.object(obj, name, value)
        patcher.start()
        self.addCleanup(patcher.stop)

    def run_it(self, words, calls, answer, desk=None, tools=None):
        if desk is not None:
            self.patch(pc, "_call", desk.call)
            self.patch(pc, "_read_screen", desk.read)
            self.patch(pc.sight, "foreground_title", desk.title)
            self.patch(uia, "tabs", lambda handle: list(desk.tabs))  # tabs are asked of Windows itself, not the screen list
            self.patch(uia, "select_tab", desk.select)
            desk.read()
        gemini = Gemini(words, calls, answer)
        self.player = FakePlayer()
        s = live.LiveSession(connect=FakeConnect(gemini), source_factory=FakeSource, player_factory=lambda: self.player,
                             tools=tools or list(pc.PC_TOOLS) + [apps.open_app], models=["live-a"], probe=lambda: True)
        s.no_answer_seconds = 0.2
        self.local = []
        s.say_local = self.local.append
        s.converse(None, say=lambda *_: None)
        return gemini

    def answers(self):
        """Which spoken pieces reached the speaker: 1 is "On it.", every other number is one answer."""
        return [chunk[0] for chunk in self.player.audio]

    def test_type_1_plus_1_in_calculator_is_typed_without_a_false_refusal(self):
        desk = FakePC("Calculator", [(200, 200, "text", "Display is 0")])
        gemini = self.run_it("type 1 + 1", [("pc_type", {"text": "1+1\n", "x": 200, "y": 200})], "Done, it shows 2.", desk)
        self.assertEqual([n for n, _a in desk.done], ["Type"], gemini.responses)
        self.assertEqual(self.asked, [])
        self.assertNotIn("said no", str(gemini.responses))

    def test_typing_in_the_windows_search_bar_needs_no_yes(self):
        desk = FakePC("Search", [(300, 700, "edit", "Text input")])
        gemini = self.run_it("type league of legends in the search bar",
                             [("pc_type", {"text": "league of legends", "x": 300, "y": 700, "press_enter": True})], "Typed it.", desk)
        self.assertEqual([n for n, _a in desk.done], ["Type"], gemini.responses)
        self.assertFalse(desk.done[0][1]["press_enter"], "typed and stopped: Enter would open something")
        self.assertEqual(self.asked, [])

    def test_a_send_after_on_it_is_still_asked_and_the_yes_counts(self):
        desk = FakePC("Chat - Google Chrome", [(400, 300, "edit", "Message")])
        gemini = self.run_it("send hello to the group", [("pc_type", {"text": "hello", "x": 400, "y": 300, "press_enter": True})],
                             "Sent.", desk)
        self.assertEqual(len(self.asked), 1, gemini.responses)
        self.assertIn("send hello to the group", self.asked[0])  # the words that started it, although "On it." ended the turn
        self.assertEqual([n for n, _a in desk.done], ["Type"])

    def test_close_four_tabs_behind_the_front_one_and_speak_once(self):
        words = ("Can you please close the tabs on the right of my browser? Four tabs specifically: "
                 "Speedtest, GitHub, Google, and YouTube.")
        desk = FakePC("Inbox - Google Chrome", tabs=["Inbox", "Speedtest by Ookla", "GitHub", "Google", "YouTube"])
        calls = [("pc_close_tab", {"title_contains": t}) for t in ("Speedtest", "GitHub", "Google", "YouTube")]
        gemini = self.run_it(words, calls, "I have closed those four tabs for you.", desk)
        self.assertEqual(desk.tabs, ["Inbox"], gemini.responses)
        self.assertEqual(len(gemini.responses), 1, "the four results go back together")
        self.assertEqual(self.answers(), [1, 11], "On it, then one answer")

    def test_a_repeated_answer_is_not_said_twice(self):
        desk = FakePC("Inbox - Google Chrome", tabs=["Inbox"])
        gemini = Gemini.send_tool_response

        async def twice(fake, function_responses):  # what 12:02 did: the same answer again and again
            await gemini(fake, function_responses)
            fake.queue.put_nowait(speaks(2, "I could not close that tab."))
            fake.queue.put_nowait(speaks(3, "I could not close that tab!"))
        self.patch(Gemini, "send_tool_response", twice)
        self.run_it("close the YouTube tab", [("pc_close_tab", {"title_contains": "YouTube"})], "I could not close that tab.", desk)
        self.assertEqual(self.answers(), [1, 11])

    def test_open_league_of_legends_game_finds_the_app_and_is_never_silent(self):
        self.patch(names, "_installed", ["League of Legends", "Calculator", "Notepad"])
        with mock.patch.object(apps.subprocess, "Popen") as popen:
            self.run_it("Open League of Legends game", [("open_app", {"app_name": "League of Legends game"})], "", tools=[apps.open_app])
        self.assertEqual(popen.call_args.args[0][-1], "League of Legends")
        self.assertEqual(len(self.local), 1, "Google said nothing, so the result is said here")
        self.assertIn("League of Legends", self.local[0].title().replace(" Of ", " of "))

    def test_show_me_never_clicks_even_with_the_overlay_off(self):
        self.patch(config, "OVERLAY", False)
        sent = []
        self.patch(pc.pcmcp, "client", lambda: pytypes.SimpleNamespace(call=lambda n, a, t=None: sent.append(n) or "done"))
        overlay.set_show_me(True)
        self.addCleanup(overlay.set_show_me, False)
        pc._call("Click", {"loc": [1, 1]})
        self.assertEqual(sent, [])


if __name__ == "__main__":
    unittest.main()
