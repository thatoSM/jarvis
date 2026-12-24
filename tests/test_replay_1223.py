"""Gate: moments from logs\\jarvis.log and data\\traces.jsonl of 23 December. Every pull request must pass these.

Each class is one moment, in the order it happened. Bug fixes add their own replay below, failing first."""
import concurrent.futures
import threading
import time
import unittest
from unittest import mock

import numpy as np

import replay
from jarvis import actionlog, bargein, config, confirm, localcmd, main, stopflag, tts, windowcmd
from jarvis import result as res
from jarvis.tools import apps, pc  # noqa: F401  (pc first: it imports tabs)
from jarvis.tools import tabs


def local(r):
    """This PC's own commands, as in wake mode."""
    r.s.local_handler, r.s.local_matcher = localcmd.try_local, localcmd.matches


def patched(test, target, name, value):
    patch = mock.patch.object(target, name, value)
    patch.start()
    test.addCleanup(patch.stop)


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


if __name__ == "__main__":
    stopflag.clear()
    unittest.main()
