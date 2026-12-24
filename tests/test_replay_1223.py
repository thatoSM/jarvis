"""Gate: moments from logs\\jarvis.log and data\\traces.jsonl of 23 December. Every pull request must pass these.

Each class is one moment, in the order it happened. Bug fixes add their own replay below, failing first."""
import asyncio
import concurrent.futures
import tempfile
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

import numpy as np

import replay
import test_live_drops as drops
from jarvis import actionlog, bargein, config, confirm, conversation, enrol, hearing, live, localcmd, main, names, speakerid, stopflag, tts, windowcmd
from jarvis.gain import AutoGain
from jarvis import result as res
from jarvis.humantest import realcheck
from jarvis.tools import apps, pc  # noqa: F401  (pc first: it imports tabs)
from jarvis.tools import tabs

REAL_OPEN_APP, REAL_OPEN_WEBSITE = apps.open_app, apps.open_website


def local(r):
    """This PC's own commands, as in wake mode."""
    r.s.local_handler, r.s.local_matcher = localcmd.try_local, localcmd.matches


def patched(test, target, name, value):
    patch = mock.patch.object(target, name, value)
    patch.start()
    test.addCleanup(patch.stop)


class At1924EndedByHimself(unittest.TestCase):
    """24 December 19:24: he ended the conversation as soon as the lookup had worked, before the answer was spoken."""
    ASKED = "Go to Wikipedia, search for Table Mountain, and tell me how high it is."
    ANSWER = "According to the Table Mountain page, it is 1,084.6 metres high."

    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        for name, value in (("DATA_DIR", Path(folder.name)), ("FOLLOWUP_SECONDS", config.FOLLOWUP_DEFAULT), ("LIVE_FOLLOWUP_SECONDS", 30.0)):
            patch = mock.patch.object(config, name, value)  # WHY: other tests leave short times behind
            patch.start()
            self.addCleanup(patch.stop)
        stopflag.clear()
        self.r = replay.Replay(self)

        def web_lookup(site: str, search: str = "", question: str = ""):
            return res.ok("Elevation: 1,084.6 m", "read the page")
        self.r.tool(web_lookup)

    def test_end_after_a_finished_job_is_refused_and_the_answer_is_heard(self):
        r = self.r
        r.recv(said=self.ASKED)
        r.says("On it.")
        r.calls("web_lookup", site="wikipedia", search="Table Mountain", question="how high is it")
        self.assertIn("NOT ENDED", r.calls("conversation_control", action="end"))
        self.assertFalse(r.c.ending)
        self.assertTrue(r.says(self.ANSWER))
        self.assertEqual(r.s._window(r.c), conversation.AFTER_JOB)
        log = (config.DATA_DIR / "conversation-decisions.jsonl").read_text(encoding="utf-8")
        self.assertIn("end refused", log)
        self.assertIn("Table Mountain", log)

    def test_a_goodbye_while_the_answer_is_owed_does_not_cut_it(self):
        r = self.r
        r.recv(said=self.ASKED)
        r.says("On it.")
        r.calls("web_lookup", site="wikipedia", search="Table Mountain")
        r.recv(said="that's all, bye")
        r.calls("conversation_control", action="end")
        self.assertTrue(r.c.ending)
        self.assertTrue(r.says(self.ANSWER))

    def test_the_closing_time_waits_for_the_answer(self):
        r = self.r
        r.c.ending, r.c.turn_done, r.c.answering_here = True, True, True
        r.s._countdown(r.c, r.p, r.t + 60)
        self.assertIsNone(r.c.deadline)

    def test_an_end_asked_before_your_words_arrived_is_carried_out(self):
        r = self.r
        r.calls("conversation_control", action="end")
        r.recv(said="okay bye")
        r.recv(turn_complete=True)
        self.assertTrue(r.c.ending)

    def test_only_a_whole_goodbye_is_a_goodbye(self):
        for words in realcheck.ENDINGS + ["sala hantle", "hamba kahle, Jarvis"]:
            self.assertTrue(conversation.means_goodbye(words), words)
        for words in realcheck.LOOKALIKES + [self.ASKED, "thanks", "okay", ""]:
            self.assertFalse(conversation.means_goodbye(words), words)


class RealcheckAt1912(unittest.TestCase):
    """realcheck called good answers failures."""

    def test_spoken_numbers(self):
        self.assertTrue(realcheck.right(r"51[.,]77", "It costs fifty-one pounds and seventy-seven pence."))
        self.assertTrue(realcheck.right(r"3\.\d+", "The latest version is Python 3 15 3"))
        self.assertTrue(realcheck.right(r"1,?08\d|3,5\d\d", "It is one thousand and eighty four metres."))
        self.assertFalse(realcheck.right(r"51[.,]77", "It costs fifty-one pounds."))

    def test_on_it_is_not_the_answer(self):
        def msg(tool=None, **content):
            for key in ("output_transcription", "generation_complete", "turn_complete"):
                content.setdefault(key, None)
            return SimpleNamespace(tool_call=tool, server_content=SimpleNamespace(**content))
        ack = [msg(output_transcription=SimpleNamespace(text="On it.")), msg(generation_complete=True)]
        call = msg(tool=SimpleNamespace(function_calls=[SimpleNamespace(name="web_lookup", id="1", args={})]))
        turns = [ack + [call], [msg(output_transcription=SimpleNamespace(text="It is Maseru.")), msg(generation_complete=True)]]

        class Session:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *a):
                return False

            async def send_realtime_input(self, **kw):
                pass

            async def send_tool_response(self, **kw):
                pass

            async def receive(self):
                for m in turns.pop(0) if turns else []:
                    yield m

        client = SimpleNamespace(aio=SimpleNamespace(live=SimpleNamespace(connect=lambda **kw: Session())))
        types = SimpleNamespace(FunctionResponse=lambda **kw: kw)

        async def go():
            seen = {"task": asyncio.get_running_loop().create_future()}
            seen["task"].set_result(res.ok("Capital: Maseru", "read the page"))
            return await realcheck.live_answer(client, types, "m", "capital of Lesotho", seen)
        with mock.patch.object(live, "live_config", lambda types: None):
            self.assertEqual(asyncio.run(go()), "It is Maseru.")

    def test_this_pc_races_a_silent_google(self):
        async def silent(seen):
            await asyncio.sleep(30)
            return "late", "google"

        async def go():
            seen = {"task": asyncio.get_running_loop().create_future()}
            seen["task"].set_result(res.ok("text", "read the page"))
            return await realcheck.answer(silent, "a question", seen, local_at=0.05, limit=2.0)
        with mock.patch("jarvis.browser.lookup.local_answer", lambda words, page: "from here"):
            self.assertEqual(asyncio.run(go()), ("from here", "this PC"))


class At1057(unittest.TestCase):
    def test_open_paste_minimise(self):
        r = replay.Replay(self)
        local(r)
        opened, shown = [], []
        patched(self, apps, "open_app", lambda name: opened.append(name) or res.ok("Opened notepad.", "a new window appeared", say="Opened notepad."))
        patched(self, windowcmd, "find", lambda *a, **k: (1, "Untitled - Notepad"))
        patched(self, windowcmd, "show", lambda handle, how: shown.append(how) or True)
        patched(self, actionlog, "record", lambda *a, **k: None)
        patched(self, config, "PC_CONTROL", True)

        r.hears("Open Notepad.")
        r.relay()
        opened[:] = [name.lower() for name in opened]  # a real Windows list spells it "Notepad"
        self.assertEqual(opened, ["notepad"])
        self.assertIn("Opened notepad.", r.heard_by_you())
        self.assertFalse(r.says("Opening Notepad for you."), "the PC answered: the model's own answer is not played")
        r.finish()

        r.fake("pc_press", "Pressed ctrl+v.", question="Press ctrl+v?")
        r.hears("Paste Notepad.")
        r.answers = ["Hey Jarvis", ""]  # "Hey Jarvis" was all that was recorded as the answer
        self.assertIn("nothing was changed", r.calls("pc_press", keys="ctrl+v"))
        self.assertEqual(r.ran, [])
        r.says("No worries, I didn't paste anything.")
        r.finish()

        r.hears("Minimize Notepad.")
        r.relay()
        self.assertEqual((opened, shown), (["notepad"], [windowcmd.SW_MINIMISE]))
        self.assertIn("Minimised Notepad.", r.heard_by_you())


class At1231(unittest.TestCase):
    TABS = ["Plugins", "Installed app", "Inbox", "Video site", "Clock", "Year in review"]

    def test_the_call_of_that_day_closes_nothing_after_no(self):
        r = replay.Replay(self)
        closed = []
        r.fake("pc_tabs", "Closed 6 tabs.", question="Close 6 tabs?")
        r.hears("Close the last three tabs in my browser.")
        r.answers = ["No"]
        self.assertIn("nothing was changed", r.calls("pc_tabs", action="close_right", names=["unused"]))
        self.assertEqual((r.ran, closed), ([], []))
        self.assertFalse(r.says("I have closed the last three tabs."))

    def test_close_last_three_closes_three(self):
        r = replay.Replay(self)
        open_tabs = list(self.TABS)
        patched(self, tabs, "read_tabs", lambda: list(open_tabs))
        patched(self, tabs, "_name", lambda e: e)
        patched(self, tabs, "_select", lambda i, title: open_tabs.append(open_tabs.pop(i)) or True)
        patched(self, tabs.pc, "_call", lambda *a, **k: open_tabs.pop() and "ok")
        patched(self, tabs.pc, "wait_for_change", lambda *a, **k: None)
        r.tool(tabs.pc_tabs)
        r.hears("Close the last three tabs in my browser.")
        self.assertEqual(r.calls("pc_tabs", action="close_last", names=["three"]), "Closed 3 tabs.")
        self.assertEqual((open_tabs, r.speaker.said), (self.TABS[:3], []))


class At1546(unittest.TestCase):
    def test_type_the_name_then_close(self):
        r = replay.Replay(self)
        from jarvis.tools.memory_tools import remember_fact
        r.tool(remember_fact)
        r.fake("open_app", "Opened notepad.")
        r.fake("pc_press", "Pressed.")
        r.fake("pc_type_window", "Typed it into Notepad: the box shows it.")

        r.hears("My name is spelled s a m.")
        refused = r.calls("remember_fact", key="name", value="Sam")
        self.assertEqual(refused.status, res.REFUSED)
        r.calls("open_app", app_name="notepad")
        r.calls("pc_press", keys="ctrl+n")
        r.calls("pc_type_window", window="Notepad", text="Sam " * 5)
        self.assertFalse(r.says("I've opened a new tab in Notepad and saved your name."))
        self.assertEqual([name for name, _ in r.ran], ["open_app", "pc_press", "pc_type_window"])
        r.finish()

    def test_no_answer_to_alt_f4_presses_nothing_and_a_yes_to_ctrl_w_presses_it(self):
        r = replay.Replay(self)
        r.fake("pc_press", "Pressed.", question="Press it? (it can send, delete or close something)")
        r.hears("Close the tab that you wrote my name in and then close Notepad.")
        r.answers = [""]
        self.assertIn("I did not get a yes", r.calls("pc_press", keys="alt+f4"))
        self.assertEqual(r.ran, [])
        r.says("I didn't close the tab or Notepad")
        r.finish()
        r.hears("Yes.")
        r.answers = ["Yes, yes, yes"]
        r.calls("pc_press", keys="ctrl+w")
        self.assertEqual(r.ran, [("pc_press", {"keys": "ctrl+w"})])


class At1725(unittest.TestCase):
    NOISE = ["Chupona karibu na uwanja wa ndege.", "Tafadhali usisumbue kwa wakati huu.", "Hana shida.", "Otho, watanika.",
             "Weka taulo nyingine.", "Kama sasa nimeleta hela.", "Tafadhali"]

    def test_noise_runs_no_tool_and_asks_nothing(self):
        r = replay.Replay(self)
        r.fake("open_app", "Opened notepad.")
        r.fake("pc_press", "Pressed ctrl+n.")
        r.hears("Open Notepad and create a new tab.")
        r.calls("open_app", app_name="notepad")
        r.calls("pc_press", keys="ctrl+n")
        r.says("I opened Notepad and made a new tab.")
        r.finish()
        ran = list(r.ran)
        for words in self.NOISE:
            r.hears(words)
            r.says("I am here and ready to help whenever you need me.")
            r.finish()
        self.assertEqual((r.ran, r.speaker.said), (ran, []))


class At1748(unittest.TestCase):
    def test_speed_test_name_then_close_notepad(self):
        r = replay.Replay(self)
        r.fake("pc_tabs", "Closed 1 tab.")
        r.fake("open_app", "Opened notepad.")
        r.fake("pc_type_window", "Typed it into Notepad: the box shows it.")
        r.hears("Close the speed test tab on my screen in my browser.")
        r.calls("pc_tabs", action="close", names=["speed test"])
        self.assertTrue(r.says("I've closed the speed test tab for you."))
        r.finish()
        r.hears("Open Notepad and create a new tab, then type my name.")
        r.calls("open_app", app_name="notepad")
        r.calls("pc_type_window", window="Notepad", text="Sam")
        self.assertTrue(r.says("I've opened Notepad and typed your name."))
        r.finish()
        r.fake("pc_press", "Pressed alt+f4.", question='Press alt+f4 in "*Sam - Notepad"? (it would close unsaved work)')
        r.hears("Yeah, now close Notepad.")
        r.answers = [""]
        r.calls("pc_press", keys="alt+f4")
        self.assertNotIn("pc_press", [name for name, _ in r.ran])
        self.assertFalse(r.says("The window closed without saving."))


class YesWhileHeReads(unittest.TestCase):
    """17:48-17:50 and 12:31: you answered while the question was still being read, and nothing heard it."""
    QUESTION = 'Press alt+f4 in "*Sam - Notepad"? (it would close unsaved work)'

    def ask(self, you_at, heard):
        """His reading comes back through the mic; from frame `you_at` on you are talking over it, much louder."""
        patched(self, config, "SPEAK_COOLDOWN", 0.0)
        patched(self, config, "FOLLOWUP_SETTLE", 0.0)
        patched(self, confirm, "_asking", True)  # permission() sets this while the question is open
        frames = [0]

        class Mic:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                time.sleep(0.005)
                frames[0] += 1
                loud = you_at is not None and you_at <= frames[0] < you_at + 15
                return np.full((n, 1), 0.3 if loud else 0.02, dtype=np.float32), False

        class Voice:  # sure that every frame is speech: his voice is speech too
            def process(self, frame):
                return 0.99

            def reset(self):
                pass

        reading = concurrent.futures.Future()

        def read_aloud(text):
            done = threading.Timer(1.5, lambda: reading.done() or reading.set_result(None))
            done.start()
            self.addCleanup(done.cancel)
            return reading

        speaker = tts.Speaker(voice=object(), engine="piper")
        speaker.divert, speaker.divert_level, speaker.divert_stop = read_aloud, lambda: 0.2, lambda: None
        barge = bargein.MicBarge(vad=Voice(), open_stream=Mic, mode="wake")
        stt = mock.Mock(transcribe=lambda audio: heard)
        listen = lambda prefix=(): np.concatenate(prefix) if len(prefix) else np.zeros(0, dtype=np.float32)
        answer = main.voice_confirmer(listen, stt, speaker, barge)(self.QUESTION)
        return answer, reading.cancelled()

    def test_your_yes_is_taken_and_he_stops_reading(self):
        self.assertEqual(self.ask(you_at=40, heard="Yes."), (True, True))

    def test_your_no_is_taken_too(self):
        self.assertEqual(self.ask(you_at=40, heard="No."), (False, True))

    def test_his_own_voice_is_never_the_answer(self):
        self.assertEqual(self.ask(you_at=None, heard="Yes."), (False, False), "his echo alone started an answer")
        self.assertEqual(self.ask(you_at=40, heard="it would close unsaved work")[0], False)
        for echo in ("Shall I?", "unsaved work, yes", "Okay.", "Sure."):
            self.assertFalse(main.early_answer(echo, self.QUESTION + " Shall I?"), echo)
        self.assertFalse(main.early_answer("Yes.", 'I heard: "Yes.". Press ctrl+w? Shall I?'))


class QuietLateYes(unittest.TestCase):
    """17:49:05 "(heard nothing)", then 17:49:35 "I said yes three times": the window was 5 s and the mic is quiet."""

    def test_a_quiet_yes_after_seven_seconds_is_heard(self):
        from jarvis.wake import WakeListener
        patched(self, config, "SPEAK_COOLDOWN", 0.0)
        patched(self, config, "FOLLOWUP_SETTLE", 0.0)
        frames = [0]

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self, n):
                frames[0] += 1
                yes = 220 <= frames[0] < 232  # seven seconds in
                return np.full((n, 1), 0.006 if yes else 0.0001, dtype=np.float32), False

        listener = WakeListener.__new__(WakeListener)
        listener.mic = mock.Mock(listen=lambda dtype: Stream())
        # as measured on silero with a synthetic "yes": 0.33 at a peak of 0.005, sure from about 0.03
        listener.vad = mock.Mock(process=lambda block: 0.99 if np.abs(block).max() > 0.02 else 0.3)
        stt = mock.Mock(transcribe=lambda audio: "Yes." if np.abs(audio).max() > 0.02 else "")
        self.assertTrue(main.voice_confirmer(main.answer_recorder(listener), stt, None)("Press alt+f4?"))


class SlowYes(unittest.TestCase):
    """17:50:11 and 15:48:05: "did not finish in 25 seconds" while the yes/no question was still open."""

    def test_the_time_you_take_to_answer_does_not_count(self):
        r = replay.Replay(self)
        r.fake("pc_press", "Pressed alt+f4.", question="Press alt+f4?")
        listen = r._listen

        def think_it_over(prefix=(), *a, **k):
            time.sleep(0.1)
            r.t += 40.0
            time.sleep(0.1)
            return listen(prefix)
        confirm.set_confirmer(main.voice_confirmer(think_it_over, r, r.speaker))
        r.hears("Alt + F4, then don't save.")
        r.answers = ["Yes"]
        self.assertEqual(r.calls("pc_press", keys="alt+f4"), "Pressed alt+f4.")

    def test_a_tool_that_was_given_up_asks_nothing(self):
        r = replay.Replay(self)
        finished = threading.Event()

        def pc_click() -> str:
            time.sleep(0.1)
            r.t += 30.0  # stuck reading the screen before it gets as far as asking
            time.sleep(0.2)
            try:
                return "no question" if confirm.permission("Click 'Don't save'?") else "clicked"
            finally:
                finished.set()
        r.tool(pc_click)
        r.hears("Don't save.")
        self.assertIn("did not finish", r.calls("pc_click"))
        self.assertTrue(finished.wait(5))
        self.assertEqual(r.speaker.said, [])


class ClaimedWithNoTool(unittest.TestCase):
    """17:49:35: "I have initiated the close sequence again." No tool had been called."""
    SAID = "The application itself will prompt you to save or discard changes, so I have initiated the close sequence again."

    def test_the_claim_is_not_said(self):
        r = replay.Replay(self)
        r.hears("Yes, bro, I said yes three times.")
        self.assertFalse(r.says(self.SAID))
        r.relay()
        self.assertIn("nothing was run", r.heard_by_you())
        self.assertNotIn("initiated", r.heard_by_you())

    def test_17_25_a_tab_that_was_never_opened(self):
        r = replay.Replay(self)
        r.hears("Chaque traine everyday au reveil perfect.")
        self.assertFalse(r.says("I have opened a new tab in Notepad for you."))

    def test_what_a_tool_did_and_what_you_ask_about_the_past_may_be_said(self):
        r = replay.Replay(self)
        r.hears("Did you close it?")
        self.assertTrue(r.says("Yes, I closed it."))
        r.finish()
        r.fake("open_app", "Opened notepad.")
        r.hears("Open Notepad.")
        r.calls("open_app", app_name="notepad")
        self.assertTrue(r.says("I've opened Notepad."))


class NoiseStaysSilent(unittest.TestCase):
    """17:25-17:27: room noise came out of Google as Swahili and French, and every line was answered."""

    def test_nothing_is_said_when_this_pc_hears_no_words(self):
        r = replay.Replay(self)
        for words in At1725.NOISE + ["Ecris. Chaque traine everyday au reveil perfect.", "Okay.", "Switch it back."]:
            r.hears(words, whisper="")
            self.assertFalse(r.says("I am here and ready to help whenever you need me."), words)
            r.finish()
        self.assertNotIn("ready to help", r.heard_by_you())

    def test_you_are_answered_after_the_noise(self):
        r = replay.Replay(self)
        r.hears("Tafadhali", whisper="")
        r.says("I'm listening.")
        r.finish()
        r.hears("What is the capital of Peru?", whisper="What is the capital of Peru?")
        self.assertTrue(r.says("The capital of Peru is Lima."))


class RefusalText(unittest.TestCase):
    """15:46:31: "Not saved: the user's name is always ..., whatever the transcript says." was read aloud."""

    def test_only_the_say_text_is_spoken(self):
        from jarvis.tools.memory_tools import remember_fact
        patched(self, config, "USER_NAME", "Sam")
        r = replay.Replay(self)
        r.tool(remember_fact)
        r.fake("pc_type_window", "Typed it into Notepad: the box shows it.")
        r.hears("My name is spelled s a m.")
        r.calls("remember_fact", key="name", value="Sam")
        r.calls("pc_type_window", window="Notepad", text="Sam " * 5)
        r.says("I've opened a new tab in Notepad and typed your name five times.")
        r.relay()
        said = r.heard_by_you()
        self.assertNotIn("transcript", said)
        self.assertIn("Your name is already set to Sam, so I did not change it.", said)

    def test_no_refusal_reads_its_own_text(self):
        self.assertEqual(res.refused("Not saved: whatever the transcript says.", "name").say, "I did not do that.")


class WaitWithAnotherWindowInFront(unittest.TestCase):
    """17:50:29: "Timed out after 5.00s waiting for 'active_window': active window was 'Check Jarvis - Claude'"."""

    def test_notepad_is_found_although_another_window_is_in_front(self):
        from jarvis import fastpc, sight, winfocus
        patched(self, fastpc, "on", lambda: True)
        patched(self, winfocus, "windows", lambda: [(1, "Check Jarvis - Claude"), (2, "*Sam - Notepad")])
        patched(self, winfocus, "focus", lambda match, wait=0.3: False)  # Windows kept the other window in front
        patched(self, sight, "foreground_title", lambda: "Check Jarvis - Claude")
        done = pc._do_wait_for(window="Notepad", seconds=3)
        self.assertEqual(done.status, res.OK, done)
        self.assertIn("Another window is in front", done)


class NotepadTabHeMade(unittest.TestCase):
    """15:46:47: pc_tabs close ['Untitled'] -> "Closed 0 tabs. I could not find Untitled", just after typing in that tab."""

    def test_the_tab_he_typed_in_is_closed(self):
        from jarvis import sight, uia, winfocus
        title, notepad = ["Untitled - Notepad"], ["shopping. Unmodified.", "Untitled. Unmodified."]

        def keys(name, args, timeout=None):
            if args["shortcut"] == "ctrl+w":
                notepad.pop()
            return res.ok("Done.", "scripted")

        def typed(text):
            title[0], notepad[-1] = "*Sam Sam - Notepad", "Sam Sam. Modified."
            return res.ok("Typed it into Notepad: the box shows it.", "scripted")

        patched(self, pc, "made_tabs", [])
        patched(self, sight, "foreground_title", lambda: title[0])
        patched(self, winfocus, "front", lambda: 7)
        patched(self, winfocus, "raise_window", lambda hwnd, wait=0.3: True)
        patched(self, uia, "tabs", lambda handle: list(notepad))
        patched(self, uia, "select_tab", lambda handle, index: True)
        patched(self, tabs, "read_tabs", lambda: [])  # no browser open
        patched(self, pc, "_call", keys)
        patched(self, pc, "_type_in_notepad", typed)
        r = replay.Replay(self)
        r.tool(pc.pc_type_window)
        r.tool(tabs.pc_tabs)
        r.answers = ["yes"]
        r.calls("pc_type_window", window="Notepad", text="Sam Sam")
        done = r.calls("pc_tabs", action="close", names=["Untitled"])
        self.assertIn("Closed the Notepad tab Sam Sam.", done)
        self.assertEqual(notepad, ["shopping. Unmodified."])  # the tab you had is untouched
        self.assertIn("not saved", r.speaker.said[0])


class At0735App(unittest.TestCase):
    """07:35:42: "Open my YouTube app." -> "local command -> Opened https://www.youtube.com in the browser"."""

    def setUp(self):
        self.apps, self.sites = [], []
        patched(self, names, "_installed", ["YouTube", "Notepad"] + [f"App {i}" for i in range(30)])
        patched(self, apps, "open_app", lambda name: self.apps.append(name) or res.ok(f"Opened {name}.", "a new window appeared"))
        patched(self, apps, "open_website", lambda url: self.sites.append(url) or res.ok(f"Opened {url} in the browser.", "scripted"))

    def test_app_means_the_installed_app(self):
        for words in ("Open my YouTube app.", "Open the YouTube application.", "Jarvis, open YouTube app on my PC."):
            self.assertTrue(localcmd.matches(words), words)
            localcmd.try_local(words)
        self.assertEqual(([a.lower() for a in self.apps], self.sites), (["youtube"] * 3, []))

    def test_without_the_word_app_the_website_still_opens(self):
        localcmd.try_local("Open YouTube.")
        self.assertEqual((self.apps, self.sites), ([], ["https://www.youtube.com"]))

    def test_no_app_installed_opens_the_website_and_says_so(self):
        said = localcmd.try_local("Open the Netflix app.")
        self.assertEqual((self.apps, self.sites), ([], ["https://www.netflix.com"]))
        self.assertEqual(res.of(said).say, "There is no netflix app on this PC, so I opened the website.")

    def test_a_browser_tab_is_not_the_app(self):
        from jarvis import winfocus
        tab, app = "YouTube - Google Chrome", "YouTube"
        focused = []
        patched(self, apps, "_can_verify", True)
        patched(self, winfocus, "focus", lambda match, wait=0.3: focused.extend(t for t in (tab, app) if match(t)) or bool(focused))
        patched(self, winfocus, "windows", lambda: [])
        patched(self, actionlog, "record", lambda *a, **k: None)
        self.apps_open = REAL_OPEN_APP("youtube")
        self.assertEqual(focused, [app])

    def test_the_model_may_not_open_the_website_instead(self):
        from jarvis import intent
        intent.set_user_text("No, YouTube app, not YouTube in browser.")
        self.addCleanup(intent.set_user_text, None)
        patched(self, apps.webbrowser, "open", lambda url: self.sites.append(url) or True)
        self.assertEqual(REAL_OPEN_WEBSITE("https://www.youtube.com").status, res.REFUSED)
        self.assertEqual(self.sites, [])


class At0737Background(unittest.TestCase):
    """07:37-07:39: a video was written down as "You:" (its words are changed here). "this PC heard no words ...: not answering" and then
    "Jarvis: Opened https://www.youtube.com in the browser." was printed for it."""
    VIDEO = "more boats sailing past harbour"

    def test_ignored_talk_gets_no_reply_no_command_and_no_tool(self):
        r = replay.Replay(self)
        local(r)
        opened = []
        patched(self, apps, "open_website", lambda url: opened.append(url) or res.ok("Opened it.", "scripted"))
        r.c.local_answer = "Opened https://www.youtube.com in the browser."  # left over from 07:35:42
        r.fake("open_app", "Opened youtube.")
        r.hears(self.VIDEO, whisper="")
        r.recv(said=" open youtube")  # a late scrap of the same turn
        r.settle()
        self.assertEqual(r.calls("open_app", app_name="youtube"), live.ALREADY_DONE)
        self.assertFalse(r.says("Sure, opening it."))
        self.assertEqual((opened, r.ran), ([], []))
        self.assertNotIn("Opened", r.heard_by_you())

    def test_the_local_answer_is_not_kept_after_the_turn_has_closed(self):
        r = replay.Replay(self)
        r.c.local_answer = "Opened it."  # the command finished after Google had closed the turn
        r.s._note_local(r.c, "Open my YouTube app.", "Opened it.", r.lines.append)
        self.assertEqual(r.c.local_answer, "")

    def test_you_are_answered_after_it(self):
        r = replay.Replay(self)
        r.hears("Tafadhali", whisper="")
        self.assertFalse(r.says("I'm listening."))
        r.finish()
        r.hears("What is the capital of Peru?", whisper="What is the capital of Peru?")
        self.assertTrue(r.says("The capital of Peru is Lima."))

    def turn(self, r, words, whisper, answer):
        r.hears(words, whisper=whisper)
        r.says(answer)
        r.playing_ends()

    def closes_at(self, r):
        r.s._countdown(r.c, r.p, r.t)
        return r.c.deadline

    def test_only_speech_this_pc_hears_keeps_the_line_open(self):
        r = replay.Replay(self)
        self.turn(r, "Yes, that's correct. Thank you very much.", "Yes, that is correct.", "You are very welcome.")
        first = self.closes_at(r)
        self.assertIsNotNone(first)
        r.t += 20.0
        self.turn(r, "the tides there are a bit stronger, you know, anything from a", "", "I'm listening, please go ahead.")
        r.c.last_voice_at = r.t  # the video is loud in the mic
        self.assertLessEqual(self.closes_at(r), max(first, r.t))
        r.t += 20.0
        self.assertLessEqual(self.closes_at(r), r.t)

    def test_your_own_next_sentence_starts_the_30_seconds_again(self):
        r = replay.Replay(self)
        self.turn(r, "Thank you very much.", "Thank you very much.", "You are welcome.")
        first = self.closes_at(r)
        r.t += 20.0
        self.turn(r, "I went to Peru last year.", "I went to Peru last year.", "That sounds lovely.")
        self.assertGreater(self.closes_at(r), first + 15.0)

    def test_07_38_21_no_reconnect_for_speech_this_pc_cannot_hear(self):
        for whisper, reconnect in (("", False), ("Open Notepad.", True)):
            r = replay.Replay(self)
            r.s.transcribe = lambda audio, w=whisper: w
            r.s._recent.append(bytes(3200))
            r.c.phrase_at = r.c.phrase_ended = r.t
            r.t += 5.0

            async def go():
                first = r.s._still_silent(r.c, r.t, r.lines.append)
                while r.c.checks:
                    await asyncio.sleep(0.01)
                return first, r.c.phrase_at is not None and r.s._still_silent(r.c, r.t, r.lines.append)
            self.assertEqual(asyncio.run(go()), (False, reconnect), whisper)


class At0733QuietMic(unittest.TestCase):
    """07:33:01: boosted 14 times every start, and the advice did not say which setting."""

    def test_the_setting_is_named_once(self):
        import tempfile
        from pathlib import Path
        folder = Path(tempfile.mkdtemp())
        log, marker = folder / "wake.csv", folder / "told.txt"
        mic = "Microphone (Realtek(R) Audio)"
        log.write_text("gain\n" + "16.0\n14.0\n14.2\n15.5\n", encoding="utf-8")
        said = hearing.mic_advice_once(log, mic, marker)
        for part in ("Settings, System, Sound, Input", mic, "Input volume", "Microphone Boost"):
            self.assertIn(part, said)
        self.assertEqual(hearing.mic_advice_once(log, mic, marker), "")
        log.write_text("gain\n" + "2.0\n" * 30, encoding="utf-8")
        self.assertEqual(hearing.mic_advice_once(log, mic, marker), "")
        self.assertFalse(marker.exists())


class At1750PcControl(unittest.TestCase):
    """17:50:11 "pc_press did not finish in 25 seconds" (the yes/no question was still waiting), 17:50:29 WaitFor
    "active window was 'Check Jarvis - Claude'", and 20:24:40 "FAILED: Single left clicked" for a click that opened the video."""

    def test_alt_f4_waits_for_your_answer(self):
        r = replay.Replay(self)
        r.fake("pc_press", "Pressed alt+f4.", question="Press alt+f4 in Notepad?")
        r.hears("Alt + F4, then don't save.")
        real = r._listen

        def slow(*a, **k):
            r.t += 26.0  # the question, "I did not get that", and your answer
            time.sleep(0.2)  # as long as it takes the give-up clock to look again
            return real(*a, **k)
        confirm.set_confirmer(main.voice_confirmer(slow, r, r.speaker))
        r.answers = ["yes"]
        self.assertNotIn("did not finish", r.calls("pc_press", keys="alt+f4"))
        self.assertEqual([name for name, _ in r.ran], ["pc_press"])

    def test_the_window_is_brought_to_the_front_before_waiting(self):
        from jarvis import fastpc, winfocus
        order = []
        patched(self, fastpc, "on", lambda: False)
        patched(self, winfocus, "focus", lambda match, wait=0.3: order.append(("front", match("*Sam - Notepad"))) or True)
        patched(self, pc, "_call", lambda name, args, timeout=None: order.append((name, True)) or res.ok("Found.", "scripted"))
        self.assertEqual(pc._do_wait_for(text="Save", window="Notepad", seconds=5).status, res.OK)
        self.assertEqual(order, [("front", True), ("WaitFor", True)])

    def test_a_click_that_changed_the_window_title_is_not_failed(self):
        from jarvis import sight
        patched(self, sight, "foreground_title", lambda: "Harbour Tour Video - YouTube - Google Chrome")
        patched(self, pc, "picture_changed", lambda *a, **k: False)
        patched(self, pc, "_shot", frozenset({("link", "video", "w")}))
        verdict, _state = pc._verify("click", "", pc._shot, "", None, titled="Results - YouTube - Google Chrome")
        self.assertEqual(verdict.status, res.OK)


class OneSecondIsNotEnough:
    """Stands in for the speaker model. Loud is you, soft is someone else; under 2 s of your own speech scores low."""

    def embed(self, audio):
        voiced, seconds = speakerid.voiced_only(audio)
        if seconds < config.SPEAKER_MIN_SPEECH:
            return None
        mine = float(np.sqrt(np.mean(voiced ** 2))) >= 0.1 and seconds >= 2.0
        return np.array([1.0, 0.0] if mine else [0.0, 1.0], np.float32)


def lock(embedder=None):
    log = Path(tempfile.mkdtemp()) / "scores.csv"
    return speakerid.Verifier(embedder or OneSecondIsNotEnough(), np.array([[1.0, 0.0]], np.float32), 0.55, log_path=log)


class At0948SpeakerLock(unittest.TestCase):
    """24 December 09:48 to 09:55: your follow-ups scored 0.03 to 0.13 right after enrol, and Jarvis reconnected for
    "you spoke and nothing from Google" after audio the lock had not accepted."""

    def gate(self):
        self.t = 0.0
        return speakerid.StreamGate(lock(), clock=lambda: self.t, say=lambda line: None)

    def feed(self, gate, level, seconds):
        out = b""
        for _ in range(int(seconds / 0.128)):
            self.t += 0.128
            x = np.random.default_rng(int(self.t * 1000)).standard_normal(2048) * level
            out += b"".join(gate.feed(np.clip(x * 32767, -32767, 32767).astype(np.int16).tobytes()))
        return np.abs(np.frombuffer(out, dtype=np.int16))

    def test_your_voice_is_not_judged_on_its_first_second(self):
        gate = self.gate()
        sent = self.feed(gate, 0.2, 3.0)
        self.assertEqual(gate.rejected, 0)
        self.assertGreater(sent[:2048].max(), 1000, "from the first word")

    def test_room_hiss_lifted_by_the_mic_gain_is_not_judged_as_you(self):
        gate = self.gate()
        self.feed(gate, 0.032, 10.0)  # hiss 0.002 x the 16x gain: above the old fixed level of 0.03
        sent = self.feed(gate, 0.2, 3.0)
        self.assertGreater(sent[-2048:].max(), 1000, "your words after the hiss reach Google")

    def test_someone_else_is_still_kept_out(self):
        gate = self.gate()
        sent = self.feed(gate, 0.06, 4.0)
        self.assertEqual(sent.max(), 0)
        self.assertEqual(gate.rejected, 1)

    def test_rejected_audio_is_not_you_speaking(self):
        for name, value in (("GEMINI_API_KEY", config.GEMINI_API_KEY or "fake"), ("FOLLOWUP_SECONDS", 0.4),
                            ("LIVE_NO_SPEECH_SECONDS", 1.0)):
            patched(self, config, name, value)
        stopflag.clear()
        patched(self, speakerid, "current", lambda *a, **k: lock())

        class Video:  # soft parts slip under the lock's level, loud parts are judged and rejected
            def __init__(self, mic, muted):
                self.stopped = False

            def start(self, on_chunk):
                async def play():
                    soft, loud, quiet = (np.full(2048, v, np.int16).tobytes() for v in (800, 2000, 0))
                    while not self.stopped:
                        for block in [soft] * 6 + [loud] * 6 + [quiet] * 8:
                            on_chunk(block)
                            await asyncio.sleep(0.02)
                self.task = asyncio.get_running_loop().create_task(play())

            def stop(self):
                self.stopped = True

        class Vad:
            def process(self, frame):
                return 1.0 if np.abs(frame).mean() > 0.01 else 0.0

        connect = drops.Connect(*[drops.FakeSession([]) for _ in range(4)])
        lines = []
        s = live.LiveSession(connect=connect, source_factory=Video, player_factory=drops.FakePlayer, models=["m"],
                             probe=lambda: True)
        s.local_speak, s.vad_factory, s.unheard_seconds = (lambda text: None), Vad, 0.3
        patched(self, config, "LIVE_MAX_SECONDS", 3.0)
        with mock.patch.object(live.memory, "save_message"):
            s.converse(None, say=lines.append)
        self.assertEqual([line for line in lines if "nothing from Google" in line], [])
        self.assertEqual(len(connect.configs), 1)

    def test_enrol_takes_a_short_question(self):
        self.assertEqual(enrol.MIN_VOICED, 0.8)


REAL_AUDIO = Path(__file__).resolve().parent.parent / "data" / "enrol-audio"


@unittest.skipUnless(list(REAL_AUDIO.glob("me-*.wav")) and config.ROOT.joinpath("data", "voiceprint.npz").exists(),
                     "needs your own recordings: .\\run.ps1 -Mode enrol (they stay on this PC)")
class RecordedVoice(unittest.TestCase):
    """Your own enrolment recordings (and a video, if you recorded one) through the live path: gain, then the lock."""

    @classmethod
    def setUpClass(cls):
        cls.embedder = speakerid.Embedder(config.ROOT / "data" / "models" / config.SPEAKER_MODEL.name)
        cls.voices, cls.threshold = speakerid.load_voiceprint(config.ROOT / "data" / "voiceprint.npz")

    def heard(self, path, voices):
        verdicts = []
        verifier = speakerid.Verifier(self.embedder, voices, self.threshold, log_path=Path(tempfile.mkdtemp()) / "s.csv")
        check = verifier.check
        verifier.check = lambda audio, where="": (verdicts.append(check(audio, where)), verdicts[-1])[1]
        t = [0.0]
        gate, gain = speakerid.StreamGate(verifier, clock=lambda: t[0], say=lambda line: None), AutoGain(block_seconds=0.128)
        raw = np.concatenate([enrol.load_wav(path), np.zeros(32000, np.float32)])
        for i in range(0, len(raw) - 2047, 2048):
            t[0] += 0.128
            gate.feed(gain.apply(np.clip(raw[i:i + 2048] * 32768, -32768, 32767).astype(np.int16)).tobytes())
        print(f"{path.name}: " + ", ".join(f"{v.score:.2f} ({v.voiced:.1f} s)" for v in verdicts))
        return gate

    def test_your_sentences_get_through(self):
        for path in sorted(REAL_AUDIO.glob("me-*.wav")):
            index = int(path.stem.split("-")[1])
            others = np.delete(self.voices, index, axis=0) if index < len(self.voices) else self.voices
            with self.subTest(path.name):
                self.assertEqual(self.heard(path, others).rejected, 0)

    def test_the_video_stays_out(self):
        path = REAL_AUDIO / "other.wav"
        if not path.exists():
            self.skipTest("no video recorded: python -m jarvis.enrol --video")
        self.assertEqual(self.heard(path, self.voices).accepted, 0)


if __name__ == "__main__":
    stopflag.clear()
    unittest.main()
