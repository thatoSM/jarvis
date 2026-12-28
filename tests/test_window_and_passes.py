"""The window that gets read, two realtest checks that passed or left mess wrongly, and "On it." with no tool."""
import unittest
from unittest import mock

import test_commands  # noqa: F401  (installs the offline fakes)
import test_live

from jarvis import config, live, localcmd, screenread
from jarvis.realtest import cases, run
from jarvis.tools import apps
from jarvis import result as res

m, c = test_live.msg, test_live.content


class PickTheWindow(unittest.TestCase):
    def test_a_page_whose_title_starts_with_jarvis_is_a_normal_window(self):
        for title in ("Jarvis test maths jarvis-test - Google Chrome", "Jarvis build brief", "jarvis", "Windows-MCP - GitHub - Google Chrome"):
            wins = [(1, 300, title, True), (2, 400, "Windows PowerShell", True)]
            self.assertEqual(screenread.pick_window(wins, our_pid=100), 1, title)

    def test_jarvis_windows_are_known_by_process_including_the_everyday_one(self):
        wins = [(1, 100, "Jarvis bar", True), (2, 555, "tk", True), (3, 300, "Notepad", True)]
        self.assertEqual(screenread.pick_window(wins, our_pid=100, own_pids={555}), 3)

    def test_the_picture_check(self):
        with mock.patch.object(run.env, "IS_WIN", True):
            self.assertEqual(run.wrong_picture([5], 5), "")
            for sent in ([], [6], [None], [5, 6]):
                self.assertTrue(run.wrong_picture(sent, 5), sent)


class SearchOnTheTaskbar(unittest.TestCase):
    def setUp(self):
        patch = mock.patch.object(localcmd, "ENABLED", True)  # another test file switches local commands off
        patch.start()
        self.addCleanup(patch.stop)

    def test_it_uses_windows_search_and_never_the_web(self):
        for words in ("Search for Clock on the taskbar and open it.", "search for character map in windows search and open it"):
            with mock.patch.object(apps, "windows_search", return_value="Opened clock.") as found, mock.patch.object(apps, "open_website") as web:
                self.assertEqual(localcmd.try_local(words), "Opened clock.", words)
            found.assert_called_once()
            web.assert_not_called()

    def test_typing_only_goes_to_the_model_and_so_does_a_web_search(self):
        with mock.patch.object(apps, "open_website", return_value="Opened it.") as web:
            self.assertIsNone(localcmd.try_local("search for notepad in the windows search bar"))
            web.assert_not_called()
            self.assertIsNone(localcmd.try_local("search for cats"))  # a question for the model, never a page

    def test_only_the_clock_app_passes(self):
        with mock.patch.object(cases, "_wait", lambda test, seconds=8.0: test()):
            with mock.patch.object(cases.env, "titles", return_value=["clock on the taskbar - Google Search - Google Chrome"]):
                self.assertFalse(cases.clock_app("")[0])
            with mock.patch.object(cases.env, "titles", return_value=["Clock"]):
                self.assertTrue(cases.clock_app("")[0])


class OnlyANewYouTubeTab(unittest.TestCase):
    def test_old_tabs_do_not_pass(self):
        self.assertIsNone(cases.newly_opened({1: 5}, {1: [0, 1, 2, 3, 4]}))

    def test_a_new_tab_or_window_is_found(self):
        self.assertEqual(cases.newly_opened({1: 1}, {1: [0, 3]}), (1, 3))
        self.assertEqual(cases.newly_opened({1: 1}, {1: [0], 2: [0]}), (2, 0))

    def test_the_case(self):
        case = next(x for x in cases.CASES if x.id == "log_youtube")
        self.assertEqual((case.fresh, case.opens), ("YouTube", ()))


class PromisedAndDidNothing(unittest.TestCase):
    def run_turns(self, *turns, tool=None):
        session = test_live.FakeSession([list(turns)])
        texts, send = [], session.send_realtime_input

        async def record(audio=None, text=None, **kw):
            if text:
                texts.append(text)
            else:
                await send(audio=audio, **kw)
        session.send_realtime_input = record

        def pc_click() -> str:
            """Click."""
            return res.ok("Clicked.", "the screen changed")
        s, _ = test_live.make(session, tools=[tool or pc_click])
        spoken = []
        s._player_factory, s.say_local = test_live.FakePlayer, spoken.append
        with mock.patch.object(config, "FOLLOWUP_SECONDS", 0.2), mock.patch.object(config, "GEMINI_API_KEY", "fake"), \
                mock.patch.object(config, "SPEAK_COOLDOWN", 0.05), mock.patch.object(live, "RELAY_WAIT", 0.3), \
                mock.patch.object(live, "TOOL_WAIT", 0.3), mock.patch.object(live.memory, "save_message"):
            s.no_answer_seconds = 0.4
            s.converse(None, say=lambda *_: None)
        return texts, spoken

    def ack(self):
        return (m(server_content=c(input_transcription=test_live.said("use the calculator to work out six times seven"))),
                m(server_content=c(model_turn=test_live.audio(), output_transcription=test_live.said("On it."))),
                m(server_content=c(turn_complete=True)))

    def test_prompted_once_then_one_honest_sentence(self):
        texts, spoken = self.run_turns(*self.ack())
        self.assertEqual([live._NUDGE in t for t in texts].count(True), 1)
        self.assertEqual(spoken, [live.DID_NOTHING])

    def test_words_instead_of_a_tool_after_the_prompt_are_not_played(self):
        texts, spoken = self.run_turns(*self.ack(), 0.5, m(server_content=c(output_transcription=test_live.said("Done, it shows 42."))),
                                       m(server_content=c(turn_complete=True)))
        self.assertEqual(spoken, [live.DID_NOTHING])

    def test_a_tool_call_after_on_it_is_not_prompted(self):
        call = mock.Mock(id="1", args={})
        call.name = "pc_click"
        texts, spoken = self.run_turns(*self.ack(), 0.1, m(tool_call=mock.Mock(function_calls=[call])),
                                       m(server_content=c(model_turn=test_live.audio(), output_transcription=test_live.said("Clicked it."))),
                                       m(server_content=c(turn_complete=True)))
        self.assertEqual((texts, spoken), ([], []))



class AScreenAnswerFromMemoryIsNeverPlayed(PromisedAndDidNothing):
    def ask(self):
        return (m(server_content=c(input_transcription=test_live.said("solve the question on my screen"))),
                m(server_content=c(model_turn=test_live.audio(), output_transcription=test_live.said("The answer is Jupiter."))),
                m(server_content=c(turn_complete=True)))

    def test_prompted_once_then_one_honest_sentence(self):
        def pc_read_screen() -> str:
            """Read."""
            return res.ok("A maths question.", "read")
        with mock.patch.object(config, "PC_CONTROL", True):
            texts, spoken = self.run_turns(*self.ask(), tool=pc_read_screen)
        self.assertEqual([live._READ_IT in t for t in texts].count(True), 1)
        self.assertEqual(spoken, [live.NOT_LOOKED])

    test_words_instead_of_a_tool_after_the_prompt_are_not_played = None
    test_a_tool_call_after_on_it_is_not_prompted = None

if __name__ == "__main__":
    unittest.main()
