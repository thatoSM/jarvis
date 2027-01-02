"""The end of a job: a question asked with it is answered, and "done" is only said for what was proven."""
import unittest

import test_solver as ts
from jarvis import request, solver
from jarvis import result as res
import json

WEEK = "Monday Tuesday Wednesday Thursday Friday Saturday Sunday"
DAYS = "Open Notepad, type the days of the week, and tell me how many lines there are"


class Checked(ts.Base):
    """The fast way ran and reported all well, so the loop only checks."""

    def checked(self, words, pc, fast, *replies):
        self.replies, self.prompts = list(replies), []

        def model(prompt):
            self.prompts.append(prompt)
            return json.dumps(self.replies.pop(0) if self.replies else {"give_up": "no more ideas"})
        req = request.Request(words)
        for name, args, result in fast:
            req.record(name, args, result)
        self.job = solver.Job(req, words, pc.run, pc.look, model=model)
        self.assertTrue(self.job.check)
        return self.job.solve()

    def test_the_question_at_the_end_is_answered(self):
        pc = ts.PC("days - Notepad")
        pc.text["days - Notepad"] = WEEK
        said = self.checked(DAYS, pc, [("pc_steps", {"steps": "type the days"}, res.ok("All 5 steps done", "checked"))],
                            ts.goals(("Open Notepad", ts.opened("Notepad")), ("type the days of the week", {"kind": "shows", "window": "Notepad", "text": "Sunday"}),
                                     ("tell me how many lines there are", ts.ANSWER)),
                            {"answer": "There are 7 lines."})
        self.assertEqual(said, "There are 7 lines.")

    def test_the_question_is_answered_after_a_link_was_opened(self):
        pc = ts.PC("Song - Chrome")
        said = self.checked("play the song and tell me who sings it", pc,
                            [("pc_open_link", {"text": "Song"}, res.ok("Opened.", "checked"))],
                            ts.goals(("play the song", ts.opened("Song")), ("and tell me who sings it", ts.ANSWER)),
                            {"answer": "Adele sings it."})
        self.assertEqual(said, "Adele sings it.")

    def test_what_cannot_be_checked_is_named(self):
        pc = ts.PC("Mixer")
        said = self.checked("turn the volume up", pc, [("system_action", {"action": "volume_up"}, res.ok("Done.", "sent"))],
                            ts.goals(("turn the volume up", {"kind": "unchecked"})))
        self.assertEqual(said, "I did this, but could not confirm it: turn the volume up.")


if __name__ == "__main__":
    unittest.main()


EXCEPT = "Close everything except the browsers and the Claude app"


def desk(*extra):
    pc = ts.PC("News - Google Chrome", "Claude", "Discord", "Paint - Paint", *extra)
    pc.run = lambda name, args, ran=pc.ran: _press(pc, name, args)
    return pc


def _press(pc, name, args):
    pc.ran.append((name, args))
    if name == "pc_press" and args.get("keys") == "alt+f4":
        pc.windows.pop(args["target"], None)
        return res.ok("Pressed.", "the window is gone")
    return res.failed("nothing happened", "no_change")


class Except(ts.Base):
    def go(self, words, pc, plan, yes=False):
        self.asked = []

        def ask(question):
            self.asked.append(question)
            if yes:
                return None
            no = res.refused("no", "user_no", "You said no, so I changed nothing.")
            confirm.current().end(no)  # what the real question does with a no
            return no
        from unittest import mock
        from jarvis import confirm
        with mock.patch.object(confirm, "permission", ask):
            return self.solve(words, pc, plan)

    def test_one_goal_called_everything(self):
        pc = desk()
        said = self.go(EXCEPT, pc, ts.goals((EXCEPT, ts.gone("everything"))))
        self.assertEqual(list(pc.windows), ["News - Google Chrome", "Claude"])
        self.assertIn("I closed Discord and Paint.", said)
        self.assertIn("I left Google Chrome and Claude open", said)
        self.assertEqual(self.asked, [])

    def test_one_goal_per_window_and_jarvis_is_never_closed(self):
        pc = desk("Jarvis", "Program Manager")
        self.go(EXCEPT, pc, ts.goals(("Close everything", ts.gone("Discord")), ("except the browsers", ts.gone("Paint"))))
        self.assertEqual(list(pc.windows), ["News - Google Chrome", "Claude", "Jarvis", "Program Manager"])

    def test_unsaved_notepad_is_asked_last_and_a_no_keeps_it(self):
        pc = desk("*essay - Notepad")
        pc.windows = dict(reversed(list(pc.windows.items())))
        said = self.go(EXCEPT, pc, ts.goals((EXCEPT, ts.gone("everything"))))
        self.assertEqual(len(self.asked), 1)
        self.assertIn("*essay - Notepad", pc.windows)
        self.assertNotIn("Discord", pc.windows)
        self.assertNotIn("Paint - Paint", pc.windows)
        self.assertIn("Still open: Notepad, because you said no.", said)

    def test_a_kept_name_with_no_window_is_asked_first(self):
        pc = desk()
        words = "Close everything except Spotify"
        said = self.go(words, pc, ts.goals((words, ts.gone("everything"))))
        self.assertEqual(len(pc.windows), 4)
        self.assertIn("spotify", self.asked[0])
        self.assertIn("closed nothing", said)


EDGE = "Wikipedia - Microsoft\u200b Edge"


class Beside(ts.Base):
    WORDS = "Open Edge, go to Wikipedia, and then put Notepad next to it"

    def setUp(self):
        super().setUp()
        from unittest import mock
        from jarvis import winfocus
        self.frames = {1: (0, 0, 1920, 1040), 2: (0, 0, 1920, 1040)}

        def beside(a, b):
            self.frames[a], self.frames[b] = (0, 0, 960, 1040), (960, 0, 1920, 1040)
            return True
        for name, fake in (("beside", beside), ("frame", self.frames.get), ("windows", lambda: [(1, EDGE), (2, "Untitled - Notepad")])):
            patcher = mock.patch.object(winfocus, name, fake)
            patcher.start()
            self.addCleanup(patcher.stop)

    def test_two_windows_are_placed_and_proven(self):
        pc = ts.PC(EDGE, "Untitled - Notepad")
        said = self.solve("put Notepad next to Edge", pc,
                          ts.goals(("put Notepad next to Edge", {"kind": "beside", "left": "Edge", "right": "Notepad"})))
        self.assertEqual(said, "Microsoft Edge and Notepad are side by side.")
        self.assertEqual(len(self.prompts), 1)  # the plan only

    def test_a_page_stays_proven_with_notepad_in_front(self):
        pc = ts.PC("Start")
        pc.on["open_website", "*"] = pc.opens(EDGE)

        def note(args):
            pc.windows["Untitled - Notepad"], pc.front = [], "Untitled - Notepad"
            return res.ok("Opened.", "checked")
        pc.on["open_app", "*"] = note
        said = self.solve("open Notepad, then go to Wikipedia", pc,
                          ts.goals(("open Notepad", ts.opened("Notepad")), ("then go to Wikipedia", {"kind": "page", "text": "Wikipedia"})),
                          ts.act("open_app", app_name="notepad"), ts.act("open_website", url="wikipedia.org"))
        self.assertIn("Wikipedia", said)


class Gaps(ts.Base):
    def test_a_hung_look_does_not_hang_the_job(self):
        import time
        from unittest import mock
        from jarvis import request, solver
        with mock.patch.object(solver, "LOOK_SECONDS", 0.1):
            job = solver.Job(request.Request("open Notepad"), "open Notepad", None, lambda window="": time.sleep(5))
            began = time.monotonic()
            _front, _titles, text = job.see()
        self.assertLess(time.monotonic() - began, 1.0)
        self.assertIn("in time", text)

    def test_ok_asks_only_where_the_box_would_do_harm(self):
        from unittest import mock
        from jarvis.tools import pc
        for box, asks in (("Delete File", True), ("Confirm send", True), ("Settings saved", False)):
            with mock.patch.object(pc, "_elements", [(5, 5, "button", "OK", "", box)]):
                self.assertEqual(pc._click_risk(5, 5) is not None, asks, box)
