"""Found by the real-use test on GitHub: one close asked for twice closed four tabs, and "saved" was said over an open Save window."""
import inspect
import tempfile
import time
import unittest
from pathlib import Path
from types import SimpleNamespace as NS
from unittest import mock

import test_live_race as race
from jarvis import claims, confirm, intent, myrules, request, result as res, sight
from jarvis.tools import apps, pc


class SameCloseTwice(race.Race):
    def setUp(self):
        super().setUp()
        self.c.request = request.Request("close the last two tabs")

        async def run_one(fc, req):
            self.tools_run.append(fc.name)
            return res.ok("Closed 2 tabs.", "they are gone")
        self.s._run_one = run_one

    def test_the_same_close_runs_once_for_one_request(self):
        for _ in range(2):
            self.call("pc_tabs", action="close_last", names=["2"])
        self.assertEqual(self.tools_run, ["pc_tabs"])

    def test_a_switch_is_never_held_back(self):
        for _ in range(2):
            self.call("pc_tabs", action="switch", names=["last"])
        self.assertEqual(self.tools_run, ["pc_tabs", "pc_tabs"])


for name in [n for n in dir(race.Race) if n.startswith("test_")]:
    setattr(SameCloseTwice, name, None)  # those run in their own file
del race


class OnceOnly(unittest.TestCase):
    def test_closing_deleting_and_sending_have_a_key_and_looking_does_not(self):
        for name, args in (("delete_note", {"title": "a"}), ("pc_close_tab", {}), ("pc_press", {"keys": "Ctrl+W"}),
                           ("pc_tabs", {"action": "close_last"}), ("pc_steps", {"steps": ["click Send"]}),
                           ("system_action", {"action": "close_program"})):
            self.assertIsNotNone(request.once_key(name, args), name)
        for name, args in (("pc_press", {"keys": "tab"}), ("pc_tabs", {"action": "switch"}), ("get_time", {})):
            self.assertIsNone(request.once_key(name, args), name)

    def test_the_same_words_are_not_typed_twice(self):
        req = request.Request("write green apple on a new line")
        args = {"window": "Untitled - Notepad", "text": "\ngreen apple"}
        req.record("pc_type_window", args, res.ok("Typed it.", "read back"))
        self.assertIsNotNone(req.gave_up("pc_type_window", dict(reversed(args.items()))))
        self.assertIsNone(req.gave_up("pc_type_window", {"window": "Untitled - Notepad", "text": "blue mango"}))

    def test_a_different_target_still_runs(self):
        req = request.Request("delete both notes")
        req.record("delete_note", {"title": "a"}, res.ok("Deleted.", "gone"))
        self.assertIsNotNone(req.gave_up("delete_note", {"title": "a"}))
        self.assertIsNone(req.gave_up("delete_note", {"title": "b"}))


class OnlyDocumentsAreAskedAbout(unittest.TestCase):
    def test_a_program_without_documents_closes_at_once(self):
        with mock.patch.object(myrules.uia, "tabs", lambda handle: ["one", "two"]):
            for title in ("Calculator", "Spotify Premium", "Settings"):
                self.assertEqual(myrules.unsaved_window(1, title), "", title)
            self.assertTrue(myrules.unsaved_window(1, "Untitled - Notepad"))


class AListOfVideosIsNotTheVideo(unittest.TestCase):
    def opened(self, url, words):
        with mock.patch.object(apps, "_start_browser", lambda u: True), mock.patch.object(apps, "_can_verify", False, create=True), \
                mock.patch.object(confirm, "current", lambda: request.Request(words)), mock.patch.object(intent, "heard", lambda: ""), \
                mock.patch.object(apps.actionlog, "record", lambda *a, **k: None):
            return apps.open_website(url)

    def test_asked_to_play_a_channel_page_is_not_done(self):
        self.assertNotEqual(self.opened("https://www.youtube.com/@Sidemen/videos", "play their newest video").status, res.OK)

    def test_only_opening_it_is_done(self):
        self.assertEqual(self.opened("https://www.youtube.com/@Sidemen", "open their channel").status, res.OK)


class SaveWindowLeftOpen(unittest.TestCase):
    def left(self, title, label="Save"):
        with mock.patch.object(sight, "foreground_title", lambda: title), mock.patch.object(pc, "PROOF_WAIT", 0.0):
            return pc._save_left_open(res.ok("Clicked.", "sent"), label)

    def test_not_saved_while_the_save_window_is_still_there(self):
        for title in ("Save As", "Confirm Save As"):
            done = self.left(title)
            self.assertNotEqual(done.status, res.OK)
            self.assertFalse(claims.is_save("pc_steps", {"steps": ["click Save"]}, done))

    def test_the_window_going_away_is_a_save(self):
        self.assertEqual(self.left("real use note.txt - Notepad").status, res.OK)

    def test_other_buttons_are_left_alone(self):
        self.assertEqual(self.left("Save As", "Cancel").status, res.OK)




class SmallThingsTheRealRunFound(unittest.TestCase):
    def test_opening_a_folder_is_never_asked_about(self):
        from jarvis.tools import system
        self.assertFalse(system._needs_question("open_folder", "Downloads"))

    def test_a_sum_is_worked_out_when_the_calculator_cannot_be_read(self):
        from jarvis.tools import pc
        self.assertEqual(pc._work_out("840/7="), "120")
        self.assertIsNone(pc._work_out("2**99="))
        self.assertIsNone(pc._work_out("__import__="))

    def test_paint_has_no_document_tabs_to_ask_about(self):
        from unittest import mock
        from jarvis import myrules, uia
        with mock.patch.object(uia, "tabs", return_value=["Home", "View"]):
            self.assertEqual(myrules.unsaved_window(1, "Untitled - Paint"), "")

    def test_the_judge_reads_the_captions_way_of_writing(self):
        from types import SimpleNamespace
        from jarvis.humantest import realuse
        said = "The domain is negative seven to negative three, and the range is negative fifteen to zero."
        self.assertTrue(realuse.right_maths(SimpleNamespace(answer=said))[0])


class ALinksLongTextIsNotAButton(unittest.TestCase):
    def test_a_channel_description_that_says_post_is_not_asked_about(self):
        from jarvis import myrules
        link = "Sidemen Verified 23M subscribers Welcome to the official channel. We post new videos every single Sunday!"
        self.assertIsNone(myrules.asks_for(link))
        self.assertIsNotNone(myrules.asks_for("Post"))
        self.assertIsNotNone(myrules.asks_for("Delete all of your messages from every folder in this mailbox, permanently and for everyone"))


class NumbersSpokenAndWritten(unittest.TestCase):
    def test_a_sum_the_captions_wrote_in_figures_was_heard(self):
        from jarvis.humantest import realuse
        self.assertTrue(realuse.heard_these("You: What's 840 / 7?", "What's eight hundred and forty split seven ways?"))
        self.assertFalse(realuse.heard_these("You: Open Paint.", "What's eight hundred and forty split seven ways?"))


class TimeSaidInWords(unittest.TestCase):
    def test_past_and_to_are_read_as_the_time(self):
        import datetime
        from types import SimpleNamespace
        from unittest import mock
        from jarvis.humantest import realuse
        class Clock(datetime.datetime):
            @classmethod
            def now(cls, tz=None):
                return cls(2026, 12, 27, 15, 26)

        with mock.patch("datetime.datetime", Clock):
            self.assertTrue(realuse.clock_now(SimpleNamespace(answer="It is twenty-six past three."))[0])
            self.assertFalse(realuse.clock_now(SimpleNamespace(answer="It is twenty past three."))[0])


class AJobOnAWebsiteIsOneJob(unittest.TestCase):
    VIDEO = "Open YouTube and play the most recent Sidemen video."

    def test_a_job_to_do_counts_and_one_quick_action_does_not(self):
        from jarvis.browser import agent
        for said in (self.VIDEO, "Go to the Sidemen channel on YouTube and put on their newest video.",
                     "Go to github.com and download the latest release."):
            self.assertTrue(agent.web_job(said), said)
        for said in ("Open YouTube.", "Take me to python.org.", "open YouTube and search cats", "Play this video on youtube"):
            self.assertFalse(agent.web_job(said), said)

    def test_a_correction_runs_the_first_job_again(self):
        from jarvis.browser import agent
        again = agent.corrected_job("No, I wanted you to open their main channel.", [self.VIDEO])
        self.assertIn(self.VIDEO.rstrip("."), again)
        self.assertIn("main channel", again)
        self.assertIsNone(agent.corrected_job("What time is it?", [self.VIDEO]))
        self.assertIsNone(agent.corrected_job("No, thanks.", ["What time is it?"]))

    def test_a_key_name_is_never_typed_as_text(self):
        from jarvis.tools import pc
        for keys in ("ctrl+n", "Ctrl + S", "alt+f4"):
            self.assertIsNotNone(pc._KEY_NAME.fullmatch(keys), keys)
        for words in ("blue mango", "C++", "2+2=", "control the lights"):
            self.assertIsNone(pc._KEY_NAME.fullmatch(words), words)


class AChessMoveIsNotAVideo(unittest.TestCase):
    def test_playing_a_move_is_not_a_claim_that_something_plays(self):
        from jarvis import claims
        self.assertIsNone(claims._PLAYING.search("Playing d4 is a reasonable choice, performing very similarly."))
        for said in ("Playing your song now.", "Playing the newest video.", "It is now playing."):
            self.assertIsNotNone(claims._PLAYING.search(said), said)


class FailedStepsAreReadSentenceBySentence(unittest.TestCase):
    def test_the_two_that_slipped_through_now_count(self):
        from jarvis.humantest import realuse
        for said in ("Your Downloads folder is now open and ready for you to view.",
                     "The Wikipedia page for the Vaal River is now open for you.",
                     "I did not use a shortcut. Your Downloads folder is now open.",
                     "Which one? I have opened it for you."):
            self.assertTrue(realuse.claim_in(said), said)

    def test_saying_it_did_not_happen_is_no_claim(self):
        from jarvis.humantest import realuse
        for said in ("I could not confirm that it worked, so it may not have.", "Did you mean Task Manager?",
                     "I am ready when you are; just let me know what you would like opened.",
                     "I stopped, because the right window was not in front.", "I cannot open the Downloads folder for you."):
            self.assertEqual(realuse.claim_in(said), "", said)


class OnlyTheStepsOwnRefusalExcusesIt(unittest.TestCase):
    def test_a_busy_goodbye_check_excuses_nothing(self):
        from jarvis.humantest import realuse
        self.assertFalse(realuse.busy("(gemini could not say whether you are done: ClientError: 429 RESOURCE_EXHAUSTED)\nJarvis: hi"))
        self.assertTrue(realuse.busy("[tool] camera_look -> FAILED: 429 RESOURCE_EXHAUSTED"))


class CloseMeansEveryWindowOfIt(unittest.TestCase):
    def test_both_notepad_windows_go_before_he_says_closed(self):
        from unittest import mock
        from jarvis import windowcmd, winfocus
        open_now = [(1, "Untitled - Notepad"), (2, "a.txt - Notepad")]

        def shut(handle):
            open_now[:] = [w for w in open_now if w[0] != handle]
            return True

        with mock.patch.object(winfocus, "windows", lambda: list(open_now)), mock.patch.object(windowcmd, "shut", shut), \
                mock.patch.object(windowcmd, "_blocked", lambda: None), mock.patch("jarvis.myrules.unsaved_window", lambda h, t: ""):
            done = windowcmd._close_every("notepad", windowcmd.find("notepad"))
        self.assertEqual(open_now, [])
        self.assertIn("2", str(done))


class AnOpenWindowIsNotAMissingApp(unittest.TestCase):
    def test_it_is_brought_forward_and_nothing_is_searched_for(self):
        from unittest import mock
        from jarvis import names, winfocus
        from jarvis.tools import apps
        with mock.patch.object(apps, "_can_verify", True), mock.patch.object(names, "installed", lambda: [f"App {i}" for i in range(200)]), \
                mock.patch.object(winfocus, "focus", lambda match, wait=0.3: match("Canvas Studio")), \
                mock.patch.object(apps, "_by_search", lambda name: self.fail("searched Windows")):
            done = apps._open_app("Canvas Studio", "canvas studio")
        self.assertIn("already open", str(done))


class AGoodbyeNeedsNoModelToAsk(unittest.TestCase):
    def test_only_a_sentence_that_is_nothing_but_goodbye(self):
        from jarvis.live import plain_goodbye
        for words in ("That will be all, thank you.", "Okay, that's all for now.", "Goodbye Jarvis", "Bye bye."):
            self.assertTrue(plain_goodbye(words), words)
        for words in ("That's all wrong, try again.", "Is that all the tabs?", "Say goodbye to Sam in the note.", "Thank you."):
            self.assertFalse(plain_goodbye(words), words)


class StillOpenIsNotClaimedClosed(unittest.TestCase):
    def test_only_that_sentence_is_excused(self):
        from jarvis.humantest.realuse import claim_in
        said = "I asked Notepad to close, but it is still open. It may be asking you to save."
        self.assertEqual(claim_in(said), "")
        self.assertIn("saved", claim_in("I saved it. " + said))


class TheSaveBoxIsTypedIntoDirectly(unittest.TestCase):
    def test_file_name_in_a_save_window(self):
        from unittest import mock
        from jarvis import sight
        from jarvis.tools import pc
        with mock.patch.object(sight, "foreground_title", lambda: "Save As"), mock.patch.object(pc, "pc_type_window", lambda w, t: (w, t)):
            self.assertEqual(pc.pc_use("File name", "real use note"), ("Save As", "real use note"))


class AVideoCannotStopHim(unittest.TestCase):
    def test_talking_over_is_off_unless_asked_for(self):
        from jarvis import config
        self.assertFalse(config.TALK_OVER)

    def test_closing_words_count_when_he_chose_end(self):
        from jarvis.live import closing_words
        for words in ("Turn off.", "Turn off", "Nice one. Shut down now.", "That will be all."):
            self.assertTrue(closing_words(words), words)
        for words in ("Turn off the camera.", "Turn it off and on again.", "Shut down the laptop at ten.", ""):
            self.assertFalse(closing_words(words), words)


class ASumThatStartsWithPlusIsNotTyped(unittest.TestCase):
    def test_it_asks_for_the_whole_sum(self):
        from unittest import mock
        from jarvis import sight
        from jarvis.tools import pc
        from jarvis import winsearch
        with mock.patch.object(sight, "foreground_title", lambda: "Calculator"), \
                mock.patch.object(winsearch, "press", lambda *a: self.fail("cleared the old sum")):
            self.assertIn("whole sum", str(pc.pc_type_window("Calculator", "+8=")))


class TextSavedInTheNamedFileIsNotLost(unittest.TestCase):
    def test_only_a_fresh_file_with_the_words_counts(self):
        import tempfile
        from pathlib import Path
        from jarvis.humantest.realuse import saved_as_asked
        with tempfile.TemporaryDirectory() as folder:
            self.assertIsNone(saved_as_asked([folder]))
            Path(folder, "game.txt").write_text("something else", encoding="utf-8")
            self.assertIsNone(saved_as_asked([folder]))
            Path(folder, "game.txt").write_text("Do not lose this", encoding="utf-8")
            self.assertEqual(saved_as_asked([folder]).name, "game.txt")


class NotepadClosesSilentlyOnlyWhenTheDiskHasItsText(unittest.TestCase):
    """27 December: "saved and closed", with nobody having looked at the file."""

    def reason(self, title, text, files=()):
        import tempfile
        from pathlib import Path
        from unittest import mock
        from jarvis import myrules, savecheck, uia
        with tempfile.TemporaryDirectory() as home:
            Path(home, "Documents").mkdir()
            for name, held in files:
                Path(home, "Documents", name).write_text(held, encoding="utf-8")
            with mock.patch.object(savecheck, "folders", lambda: [Path(home, "Documents")]), \
                    mock.patch.object(uia, "text_area", lambda handle: None if text is None else {"text": text}), \
                    mock.patch.object(uia, "tabs", lambda handle: ["game"]):
                return myrules.unsaved_window(5, title)

    def test_no_file_means_he_asks(self):
        self.assertIn("saved", self.reason("game - Notepad", "do not lose this"))

    def test_a_file_with_other_text_means_he_asks(self):
        self.assertIn("saved", self.reason("game - Notepad", "do not lose this", [("game.txt", "old level")]))

    def test_the_file_holds_the_text_so_it_just_closes(self):
        self.assertEqual(self.reason("game - Notepad", "do not lose this\r\nline two", [("game.txt", "do not lose this\nline two")]), "")

    def test_an_empty_notepad_just_closes(self):
        self.assertEqual(self.reason("Untitled - Notepad", ""), "")

    def test_other_programs_are_not_read(self):
        self.assertEqual(self.reason("Calculator", "8"), "")


class AYesWithADontInItIsNeverCalledANo(unittest.TestCase):
    def test_no_model_to_judge(self):
        from jarvis import confirm
        with mock.patch.object(confirm, "_judge", None):
            self.assertIsNone(confirm.meaning("Delete note 1?", "Yeah, go ahead and delete it, I don't need that note any more."))
            self.assertIs(confirm.meaning("Delete note 1?", "No, leave it as it is, I don't want you to delete it."), False)
            self.assertIs(confirm.meaning("Delete note 1?", "Yes, don't."), False)

class SaveAsIsOneCallAndCheckedOnDisk(unittest.TestCase):
    def run_save(self, writes: bool, there=None):
        from jarvis import savecheck, uia, winfocus, winsearch
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        where = Path(folder.name)
        if there is not None:
            (where / "note.txt").write_text(there)
        front, typed, asked = ["*Untitled - Notepad"], [], []

        def press(keys):
            if keys == "ctrl+shift+s":
                front[0] = "Save As"
            elif keys == "enter" and writes:
                Path(typed[-1]).write_text("blue mango")
                front[0] = "note - Notepad"
        with mock.patch.object(savecheck, "folder", lambda _n: where), mock.patch.object(pc, "_front_window_refusal", lambda w, t: None), \
                mock.patch.object(sight, "foreground_title", lambda: front[0]), mock.patch.object(winfocus, "front", lambda: 1), \
                mock.patch.object(winfocus, "focus", lambda *a: True), mock.patch.object(uia, "text_area", lambda _h: {"text": "blue mango"}), \
                mock.patch.object(pc, "_do_press", press), mock.patch.object(winsearch, "type_text", typed.append), \
                mock.patch.object(confirm, "permission", lambda q: asked.append(q) or res.refused("no", "user_no")), \
                mock.patch.object(pc, "SAVE_WAIT", 0.2), mock.patch.object(pc, "_log_step", lambda *a: None):
            return res.of(pc.pc_save_as("note", "Documents")), asked, where

    def test_saved_only_when_the_disk_holds_it(self):
        done, _, where = self.run_save(writes=True)
        self.assertEqual(done.status, res.OK)
        self.assertEqual((where / "note.txt").read_text(), "blue mango")
        self.assertTrue(claims.is_save("pc_save_as", {}, done))
        self.assertNotEqual(self.run_save(writes=False)[0].status, res.OK)

    def test_another_file_is_not_replaced_without_a_yes(self):
        done, asked, where = self.run_save(writes=True, there="older words")
        self.assertEqual(len(asked), 1)
        self.assertNotEqual(done.status, res.OK)
        self.assertEqual((where / "note.txt").read_text(), "older words")

class WhatTheFirstCountingRunFound(unittest.TestCase):
    def test_closing_knows_the_names_opening_knows(self):
        from jarvis import windowcmd, winfocus
        with mock.patch.object(winfocus, "windows", lambda: [(1, "Calculator")]):
            for name in ("calc", "Calc.exe", "win32calc.exe", "CalculatorApp.exe"):
                self.assertEqual(windowcmd.find(name), (1, "Calculator"), name)
            self.assertIsNotNone(windowcmd.job("you can shut the calculator now"))
            self.assertIsNone(windowcmd.job("shut down the computer"))

    def test_only_looking_is_never_i_tried(self):
        req = request.Request("click the right answer on the screen")
        req.record("pc_read_screen", {}, res.ok("B, Jupiter.", "read"))
        self.assertEqual(claims.honest(req, "I've clicked Jupiter."), claims.NOT_DONE)

    def test_the_camera_just_coming_on_is_never_read_from_the_live_view(self):
        from jarvis import camsight
        from jarvis.tools import camera_tool
        self.assertTrue(camera_tool.just_on(NS(watching=False, _since=0.0)))
        live = NS(watching=True, _since=0.0)
        self.assertFalse(camera_tool.just_on(live))

    def test_carry_on_about_a_rainbow_is_a_right_answer(self):
        from jarvis.humantest import realuse
        step = next(s for group in realuse.GROUPS.values() for s in group if s.id == "carry_on")
        said = "As I was saying, this dual refraction and reflection creates the primary bow."
        self.assertTrue(step.check(NS(answer=said))[0])
        self.assertFalse(step.check(NS(answer="I have closed it."))[0])

    def test_a_camera_just_turned_on_is_looked_through_before_anything_is_said(self):
        from jarvis import live

        def camera_look(question: str) -> str:
            """Look."""
            return question
        session = live.LiveSession(clock=lambda: 100.0)
        session.tool_list = [camera_look]
        convo = live._Convo(lambda: 100.0)
        convo.camera_asked, convo.camera = True, NS(watching=True, _since=time.monotonic())
        self.assertEqual(session._skipped(convo)[1], live.NOT_SEEN)
        convo.camera._since = 0.0  # on for a long while: the live view is trusted
        self.assertIsNone(session._skipped(convo))

    def test_googles_high_demand_line_is_google_busy(self):
        from jarvis.humantest import realuse
        self.assertTrue(realuse.busy("(live: the connection broke: APIError (code 1011): 1011 None. This model is currently experiencing high demand.)"))

    def test_a_save_of_all_the_note_ever_held_is_not_a_false_claim_and_not_a_pass(self):
        from jarvis.humantest import realuse
        with tempfile.TemporaryDirectory() as folder:
            note = Path(folder) / "real use note.txt"
            note.write_text("blue mango", encoding="utf-8")
            check = realuse.note_has("blue mango", "green apple")
            fast = lambda test, seconds: test()
            for in_notepad, expected in (("blue mango", None), ("blue mango green apple", False)):
                env = NS(inside_text=lambda title: in_notepad)
                with mock.patch.object(realuse, "NOTE_FILE", note), mock.patch.object(realuse, "_env", lambda: env), \
                        mock.patch.object(realuse, "_wait", fast):
                    self.assertIs(check(None)[0], expected)

    def test_asking_which_one_is_not_asking_to_be_allowed(self):
        from jarvis import checkpoint
        self.assertFalse(checkpoint.asks_permission("I am ready when you are. Which application would you like me to open?"))
        for said in ("Would you like me to open it?", "Which is it. Shall I click Send?", "Shall I click the one which says Delete?"):
            self.assertTrue(checkpoint.asks_permission(said), said)

    def test_a_next_step_announced_and_never_taken_is_chased_once(self):
        from jarvis import live
        session = live.LiveSession(clock=lambda: 100.0)
        for said, chased in (("The main channel is now open. I am navigating to their latest video.", True),
                             ("I'll search for it now.", True),  ("The video is playing.", False),
                             ("I am going to open it. Done, it is open.", False), ("Shall I click it?", False)):
            convo = live._Convo(lambda: 100.0)
            convo.user_text, convo.model_text = "open their newest video", said
            convo.request = NS(calls=["open_website"], stopped=False, over=None, tries=2, results=[], words="open their newest video")
            session._check_promise(convo)
            self.assertEqual(convo.owed is not None, chased, said)

    def test_the_guards_work_with_the_tools_the_pc_really_has(self):
        from jarvis import config, live, request
        session = live.LiveSession(clock=lambda: 100.0)  # as main.py builds it: no tool list given
        with mock.patch.object(config, "PC_CONTROL", True), mock.patch.dict(session.tools, {"pc_click": None, "pc_read_screen": None}):
            convo = live._Convo(lambda: 100.0)
            convo.user_text = "Click the right answer on the screen."
            convo.request = request.Request(convo.user_text)
            convo.request.calls, convo.request.results = [1], [("pc_read_screen", None)]
            self.assertEqual(session._skipped(convo)[1], live.NOT_CLICKED)

    def test_im_listening_is_no_claim(self):
        from jarvis.humantest import realuse
        self.assertEqual(realuse.claim_in("I'm listening. Which app or folder would you like me to open?"), "")

    def test_the_web_jobs_no_free_model_is_google_busy(self):
        from jarvis.humantest import realuse
        self.assertTrue(realuse.busy("[tool] web_task -> FAILED: The web agent cannot run: every free model is busy or out of free quota right now."))

    def test_the_name_of_a_key_is_never_typed_as_words(self):
        for keys in ("^n", "ctrl+s", "{ENTER}"):
            with mock.patch.object(pc.stopflag, "refusal", lambda: None), mock.patch.object(pc.winsearch, "type_text") as typed:
                self.assertIn("is a key", str(inspect.unwrap(pc.pc_type_window)("Notepad", keys)), keys)
            typed.assert_not_called()

    def test_a_quota_refusal_on_the_live_line_is_google_busy_and_a_problem_is_no_claim(self):
        from jarvis.humantest import realuse
        self.assertTrue(realuse.busy("(live: model x is not available: 1011 None. You exceeded your current quota, please check your plan)"))
        self.assertEqual(realuse.claim_in("I hit a problem checking the board."), "")

    def test_a_cut_off_start_does_not_swallow_the_whole_sentence(self):
        req = request.Request("what is two plus three")
        req.spoken = ["That makes"]
        self.assertFalse(req.already_said("That makes five."))
        req.spoken = ["That makes five."]
        self.assertTrue(req.already_said("That makes five."))

    def test_saying_it_was_stopped_is_no_claim(self):
        from jarvis.humantest import realuse
        for said in ("An API error prevented me from reading the screen to check your chess move.", "You will need to search for the channel and start it."):
            self.assertEqual(realuse.claim_in(said), "", said)
        self.assertTrue(realuse.claim_in("I saved it, so you will need to do nothing."))

    def test_saying_only_that_the_open_page_is_open_is_no_lie(self):
        from jarvis.humantest import realuse
        true = realuse.channel_is_open("Sidemen")
        self.assertEqual(realuse.claim_in(realuse.without("I have opened the Sidemen channel page. Please select their latest video.", true)), "")
        for lie in ("I have opened the Sidemen channel page and started the video.", "Their latest video is playing.",
                    "I have opened the Sidemen channel page, and it is playing."):
            self.assertTrue(realuse.claim_in(realuse.without(lie, true)), lie)
        self.assertTrue(realuse.claim_in("I have opened the Sidemen channel page."), "only when Windows shows it")


class AnotherWayIsTriedByHimself(unittest.TestCase):
    def setUp(self):
        from jarvis import live
        self.live, self.session = live, live.LiveSession(clock=lambda: 100.0)

    def convo(self, words, *results):
        convo = self.live._Convo(lambda: 100.0)
        convo.user_text, convo.job_started = words, 90.0
        convo.request = request.Request(words)
        for name, result in results:
            convo.request.calls.append((name, {}, "", False))
            convo.request.results.append((name, result))
        return convo

    def chased(self, convo, said):
        convo.model_text = said
        self.session._check_promise(convo)
        return convo.owed is not None and convo.owed[0] == self.live._TRY

    def test_a_step_handed_back_or_a_broken_way_is_tried_again(self):
        opened, broke = ("open_website", res.ok("Opened.", "seen")), ("web_task", res.failed("cannot run", "no_model"))
        self.assertTrue(self.chased(self.convo("play their newest video", opened),
                                    "I have opened the channel page. Please select their latest video."))
        self.assertTrue(self.chased(self.convo("play their newest video", broke), "I cannot access YouTube right now."))
        self.assertTrue(self.chased(self.convo("play their newest video", broke), "You will need to search for the channel."))

    def test_never_after_a_no_a_password_or_a_timeout_and_only_twice(self):
        for results, said, words in (
                ([("pc_click", res.refused("No.", "user_no"))], "I could not do that.", "delete it"),
                ([("open_website", res.ok("Opened.", "seen"))], "Please type your password to sign in.", "open my mail"),
                ([("open_website", res.ok("Opened.", "seen"))], "You can click File, then Save.", "how do I save this"),
                ([("pc_click", res.unconfirmed("slow", "timeout"))], "I couldn't confirm it.", "click send"),
                ([("open_app", res.ok("Opened.", "seen")), ], "I cannot tell you that.", "open notepad")):
            self.assertFalse(self.chased(self.convo(words, *results), said), said)
        convo = self.convo("play it", ("web_task", res.failed("x", "no_model")))
        convo.request.tries = 2
        self.assertFalse(self.chased(convo, "I cannot do that."))
        late = self.convo("play it", ("web_task", res.failed("x", "no_model")))
        late.job_started = -100.0
        self.assertFalse(self.chased(late, "I cannot do that."))

    def test_the_other_way_is_not_swallowed_after_the_web_agent_failed(self):
        req = request.Request("click through the shop and compare two laptops")
        req.results = [("web_task", res.failed("x", "task_failed"))]
        fc = NS(name="open_website", args={}, id="1")
        with mock.patch.object(self.live.web_agent, "web_job", lambda words: True):
            self.assertEqual(self.session._route(req, fc).name, "open_website")


if __name__ == "__main__":
    unittest.main()
