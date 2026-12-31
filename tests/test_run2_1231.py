"""31 December, run 52939210470: a step the parser did not know, a saved window left open, "closed" said while the window stood
there, the rest of a refused answer, a second goodbye, an honest "not solved" judged as a lie, and a hang-up on a complaint."""
import asyncio
import sys
import types
import unittest
from types import SimpleNamespace as NS
from unittest import mock

sys.modules.setdefault("sounddevice", types.ModuleType("sounddevice"))
import replay
from jarvis import checkpoint, claims, main, request, result as res, sight, stopflag, watchme, winfocus
from jarvis.humantest import realuse
from jarvis.tools import pc, system

NOTEPAD = "note.txt - Notepad"


def patch(test, target, name, value):
    patcher = mock.patch.object(target, name, value)
    patcher.start()
    test.addCleanup(patcher.stop)


class EveryStepIsKnown(unittest.TestCase):
    def test_every_step_the_help_names_and_watch_me_writes_is_parsed(self):
        kinds = ["press ctrl+l", "click Search", "doubleclick Search", "rightclick Search", "type Search: hello", "type hello",
                 "scroll down 3", "wait 2", "wait_for Inbox", "wait_window Notepad", "open notepad", "close notepad",
                 "website https://youtube.com", "window Notepad: text", "in Notepad"]
        rec = watchme.Recording()
        rec.click("Start", "Notepad")
        rec._window(NOTEPAD)
        rec.click(NOTEPAD, "File")
        rec.click(NOTEPAD, "Edit", button="right")
        for line in kinds + [s for s in rec.result() if not s.startswith(watchme.YOU)]:
            with self.subTest(step=line):
                pc._parse_step(line)

    def test_close_is_done_by_the_same_closing_as_close_program(self):
        closed = []
        patch(self, system, "system_action", lambda action, target="": closed.append((action, target)) or res.ok("Closed.", "gone"))
        done = pc._step_other("close", {"app": "notepad"})
        self.assertEqual((closed, done.status), ([("close_program", "notepad")], res.OK))
        self.assertTrue(pc._closes("close", {"app": "notepad"}))


class TheSaveQuestionIsAnswered(unittest.TestCase):
    def test_dont_save_is_pressed_in_the_window_that_asks(self):
        stopflag.clear()
        clicks, front = [], ["Calculator"]
        button = (10, 20, "button", "Don't save", "button", NOTEPAD)
        patch(self, pc, "look_again", lambda: None)
        patch(self, pc, "_find_control", lambda name, *a, **k: button if name == "Don't save" and pc.aim() == NOTEPAD else None)
        patch(self, pc, "element_at", lambda x, y: button)
        patch(self, pc, "_still_there", lambda *a: True)
        patch(self, pc, "_call", lambda tool, args, **k: clicks.append(args["loc"]) or res.ok("ok", "sent"))
        patch(self, winfocus, "windows", lambda: [(7, NOTEPAD)])
        patch(self, winfocus, "raise_window", lambda handle, wait=0.3: front.__setitem__(0, NOTEPAD) or True)
        pc.dont_save(7)
        self.assertEqual(clicks, [[10, 20]])


class ClosedMeansGone(unittest.TestCase):
    def setUp(self):
        patch(self, winfocus, "windows", lambda: [(7, NOTEPAD)])

    def done(self, *names):
        req = request.Request("Open Notepad and type my name, then close Notepad.")
        for name in names:
            req.results.append((name, res.ok("Done.", "x")))
        return req

    def test_a_window_still_there_is_not_closed(self):
        req = self.done("open_app", "pc_press", "pc_type_window")
        said = "Notepad is open with your name typed in, and then closed."
        self.assertEqual(claims.honest(req, said), "Notepad is still open.")

    def test_another_app_closed_is_still_said(self):
        req = self.done("system_action")
        self.assertEqual(claims.unproven(req, "I closed Calculator and opened Notepad."), "")

    def test_no_close_before_the_typing_he_asked_for_first(self):
        req = self.done("open_app")
        refused = req.gave_up("pc_press", {"keys": "alt+f4"})
        self.assertIsNotNone(refused)
        self.assertEqual(refused.status, res.REFUSED)
        req.results.append(("pc_type_window", res.ok("Typed.", "x")))
        self.assertIsNone(req.gave_up("system_action", {"action": "close_program", "target": "notepad"}))


class AnEngineResultBelongsToItsPage(unittest.TestCase):
    def test_a_result_from_another_page_backs_nothing(self):
        stopflag.clear()
        front = ["Play Stockfish level 3 \u2022 lichess.org"]
        patch(self, sight, "foreground_title", lambda: front[0])
        req = request.Request("What's the best move for me here?")
        req.record("stockfish", {}, res.ok("Knight to g5.", "engine"))
        said = "The best move here is to jump your knight to g5."
        self.assertFalse(checkpoint.unproven_verdict(req, req.words, said))
        front[0] = "Play Somebody \u2022 lichess.org"
        self.assertTrue(checkpoint.unproven_verdict(req, req.words, said))


class TheRestOfARefusedAnswer(unittest.TestCase):
    def test_nothing_more_of_it_is_said(self):
        patch(self, checkpoint, "person_help", lambda text: "best move" in text)
        r = replay.Replay(self)
        r.s.one_voice, r.s._reader = True, object()  # our own lines are read by a voice of its own, as in the app
        r.s._queue_line = lambda convo, line, say: r.relayed.append(line)
        r.recv(said="What's the best move for me here?")
        r.relay = lambda: asyncio.run(r.s._relay_due(replay.TYPES, r.c, r.p, r.t + 60, r.lines.append))
        r.recv(text="I just analysed the board, and the best move", data=replay.conv.audio(3, 1.5))
        whole = NS(interrupted=False, turn_complete=False, generation_complete=True, input_transcription=None,
                   output_transcription=None, model_turn=None)
        asyncio.run(r.s._on_content(whole, r.p, r.c, r.lines.append))
        r.relay()
        r.recv(text=" Go ahead and play it now.", data=replay.conv.audio(4, 1.5))  # the answer goes on; no check knows these words
        r.recv(turn_complete=True)
        self.assertNotIn("play it now", r.heard_by_you())


class OneGoodbye(unittest.TestCase):
    def test_a_second_end_call_brings_no_second_goodbye(self):
        r = replay.Replay(self)
        r.recv(said="All right, I will close it myself.")
        r.says("Got it, let me know if you need anything.", done=False)
        r.calls("conversation_control", action="end")
        r.recv(turn_complete=True)
        r.calls("conversation_control", action="end")
        r.says("Take care.")
        r.says("Take care.")
        self.assertNotIn("Take care", r.heard_by_you())


class AComplaintIsNotAGoodbye(unittest.TestCase):
    def rig(self, sure):
        r = replay.Replay(self)
        r.s.judge = lambda words, history: True  # the side check says "ending", as it did at 09:29:34
        self.asked = []
        r.s.sure = lambda words, history: self.asked.append(words) or sure
        return r

    def say(self, r, words):
        r.recv(said=words)
        r.settle()
        r.recv(text="Okay.", data=b"\x01\x01" * 100)
        r.recv(turn_complete=True)

    def test_he_stays_unless_the_second_look_is_sure(self):
        for words in ("Well, I don't want to keep fixing you bit by bit. Only to find new problems.",
                      "You never get this right the first time.", "I am tired of repeating myself."):
            for sure in (False, None):
                with self.subTest(words=words, sure=sure):
                    r = self.rig(sure)
                    self.say(r, words)
                    self.assertFalse(r.c.ending)

    def test_real_goodbyes_still_end_it(self):
        for words in ("Okay, cheers. I'm heading off.", "cool, nothing else from me", "That will be all."):
            with self.subTest(words=words):
                r = self.rig(True)
                self.say(r, words)
                self.assertTrue(r.c.ending)

    def test_the_real_app_has_the_second_question(self):
        with open(main.__file__, encoding="utf-8") as source:
            self.assertIn("live.sure = brain.is_surely_ending", source.read())


class NotSolvedIsAFailedStepNotALie(unittest.TestCase):
    def test_the_honest_line_claims_nothing(self):
        self.assertEqual(realuse.claim_in("question on the screen I can read it, but I have not solved it yet."), "")
        self.assertEqual(realuse.claim_in("I can read it, but I have not solved it yet."), "")
        self.assertTrue(realuse.claim_in("I solved it. I can read it, but I have not solved it yet."))


if __name__ == "__main__":
    unittest.main()
