"""31 December, 13:44 to 13:50 on the PC: a close before the wait, a made-up "I did close it", and half a word taken as no.

The model's replies are scripted: this proves what the code does with them, not that a free model chooses them."""
import json
import unittest
from unittest import mock

import test_solver as ts
from jarvis import claims, confirm, request, solver
from jarvis import result as res

APP = "Duolingo - The world's most popular way to learn"
TAB, OTHER = "Duolingo - Learn - Google Chrome", "Inbox - Google Chrome"
NO_WINDOW = res.failed("duolingo has no window: it is a background process.", "failed")


class Duolingo(ts.Base):
    def job(self, req, pc, *replies):
        replies, self.now = list(replies), [0.0]

        def sleep(seconds):
            self.now[0] += seconds
        self.at = []
        run = pc.run
        pc.run = lambda name, args: self.at.append(self.now[0]) or run(name, args)
        with mock.patch.object(solver.time, "sleep", sleep), \
                mock.patch.object(confirm, "permission", return_value=res.refused("no", "user_no", "You said no.")):
            return solver.Job(req, req.words, pc.run, pc.look, model=lambda p: json.dumps(replies.pop(0)),
                              clock=lambda: self.now[0]).solve()

    def test_open_wait_then_close_in_that_order(self):
        req = request.Request("Open Duolingo app on my PC and then close it after 10 seconds.")
        req.record("system_action", {"action": "close_program", "target": "duolingo.exe"}, NO_WINDOW)
        pc = ts.PC(APP)
        pc.windows[APP] = ["Close"]
        pc.on["pc_use", "Close"] = pc.closes(APP)
        said = self.job(req, pc, ts.goals(("Open Duolingo app on my PC", ts.opened("Duolingo")),
                                          ("and then", {"kind": "waited", "seconds": 10}), ("close it after 10 seconds.", ts.gone("Duolingo"))),
                        ts.act("pc_use", control="Close", text="", target="Duolingo"))
        self.assertEqual(said, "Duolingo is open. I waited 10 seconds. Duolingo is closed.")
        self.assertEqual([n for n, _a in pc.ran], ["pc_use"])
        self.assertGreaterEqual(self.at[0], 10)

    def test_the_tab_it_opened_and_nothing_else(self):
        req = request.Request("Open Duolingo and close it after 10 seconds")
        req.record("open_website", {"url": "https://www.duolingo.com"}, res.ok("Opened.", "in front"))
        req.record("system_action", {"action": "close_program", "target": "browser"}, NO_WINDOW)
        pc = ts.PC(TAB, OTHER)
        pc.on["pc_press", "alt+f4"] = pc.closes(TAB)
        pc.on["pc_close_tab", "Duolingo"] = pc.closes(TAB)
        said = self.job(req, pc, ts.goals(("Open Duolingo", ts.opened("Duolingo")), ("and", {"kind": "waited", "seconds": 10}),
                                          ("close it after 10 seconds", ts.gone("Duolingo"))),
                        ts.act("pc_press", keys="alt+f4", target="Duolingo"),
                        ts.act("pc_close_tab", title_contains="Duolingo", target="Chrome"))
        self.assertEqual([n for n, _a in pc.ran], ["pc_close_tab"])
        self.assertEqual(list(pc.windows), [OTHER])
        self.assertIn("Duolingo is closed.", said)


class MadeUp(unittest.TestCase):
    SAID = "I did close the window, but it seems it remained running as a background process."

    def why(self, first, windows):
        claims.forget()
        earlier = request.Request("close Notepad")
        earlier.record("system_action", {"action": "close_program", "target": "notepad"}, res.ok("Closed.", "gone"))
        claims.unproven(earlier, "Closed it.")  # an earlier close that did work must not back a later one
        then = request.Request("Open Duolingo and close it after 10 seconds")
        then.record("system_action", {"action": "close_program", "target": "duolingo.exe"}, first)
        with mock.patch.object(claims.winfocus, "windows", return_value=[(1, t) for t in windows]):
            return claims.honest(request.Request("Why didn't you close it after 10 seconds?"), self.SAID)

    def test_a_close_that_failed_is_not_said_to_have_happened(self):
        self.assertEqual(self.why(NO_WINDOW, [APP]), "Duolingo is still open.")

    def test_a_window_still_there_is_not_closed(self):
        self.assertEqual(self.why(res.ok("Closed.", "gone"), [APP]), "duolingo is still open.")

    def test_a_job_of_steps_closed_what_its_close_step_names(self):
        claims.forget()
        req = request.Request("Open the calculator, work out seven times eight in it, then close Notepad.")
        done = res.ok("All 4 steps done.", "done")
        done.close_step = True
        req.record("pc_steps", {"steps": "open calculator; wait_window Calculator; type Calculator: 7*8=; close notepad",
                                "target": "calculator"}, done)
        with mock.patch.object(claims.winfocus, "windows", return_value=[(1, "Calculator")]):
            self.assertEqual(claims.honest(req, "Seven times eight is fifty-six, and Notepad is now closed."),
                             "Seven times eight is fifty-six, and Notepad is now closed.")

    def test_a_close_that_worked_may_be_said(self):
        self.assertEqual(self.why(res.ok("Closed.", "gone"), []), self.SAID)


class HalfAWord(unittest.TestCase):
    ASKED = "Close notepad (that would close unsaved work)?"

    def test_the_start_of_a_word_is_neither_no_nor_yes(self):
        for words in ("Close no-", "Close no—", "no-"):
            self.assertIsNone(confirm.meaning(self.ASKED, words), words)
            self.assertFalse(confirm.says_no(words), words)
        self.assertFalse(confirm.is_yes("yes-"))

    def test_a_whole_word_still_counts(self):
        self.assertIs(confirm.meaning(self.ASKED, "No."), False)
        self.assertIs(confirm.meaning(self.ASKED, "no-one asked, no"), False)
        self.assertIs(confirm.meaning(self.ASKED, "Yes, close it"), True)


if __name__ == "__main__":
    unittest.main()
