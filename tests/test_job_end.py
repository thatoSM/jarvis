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
