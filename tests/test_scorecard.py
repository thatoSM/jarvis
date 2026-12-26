"""The scorecard counts what happened, and never passes what was not measured."""
import random
import unittest

import finish_line
import scorecard_replay
from jarvis import scorecard as sc


def trace(at, heard, ending="done", tool="pc_click", said="It is open.", path="live", reason=""):
    return {"time": f"2026-12-25 {at}", "path": path, "heard": heard, "said": said, "ending": ending,
            "tools": [{"tool": tool, "status": "ok", "reason": reason}] if tool else []}


WOKE = "2026-12-25 10:00:00 [wake] result: woke_by=model best_score=0.9 gain=1.0"
GOOD = [trace(f"10:{i:02d}:00", f"open app number {i}") for i in range(20)]


def states(*args):
    return [row[1] for row in sc.score(*args)]


class Score(unittest.TestCase):
    def test_a_good_evening_passes(self):
        rows = sc.score(GOOD, [], [WOKE])
        self.assertEqual(sc.verdict(rows), sc.PASS, rows)

    def test_too_little_or_nothing_recorded_is_never_a_pass(self):
        self.assertEqual(states(GOOD[:5], [], [WOKE]), [sc.SKIP] * 4)
        self.assertEqual(states(GOOD, None, [WOKE])[1], sc.SKIP)
        self.assertEqual(sc.verdict(sc.score([], None, [])), sc.SKIP)

    def test_one_in_ten_is_not_under_one_in_ten(self):
        bad = [trace("11:00:00", "close the lamp", "failed"), trace("11:10:00", "press the bell", "failed")]
        self.assertEqual(states(GOOD[:18] + bad, [], [WOKE])[2], sc.FAIL)
        self.assertEqual(states(GOOD[:19] + bad[:1], [], [WOKE])[2], sc.PASS)

    def test_a_correction_makes_a_done_false(self):
        wrong = {"time": "2026-12-25 10:19:30", "heard": "no, the other one", "about": "open app number 3"}
        row = sc.score(GOOD, [wrong], [WOKE])[1]
        self.assertEqual(row[1], sc.FAIL)
        self.assertIn("number 3", row[3][0])

    def test_your_own_no_is_not_a_failure_unless_you_ask_again(self):
        no = trace("11:00:00", "press search mail", "failed", reason="user_no")
        self.assertIn("0 of 21", sc.score(GOOD + [no], [], [WOKE])[2][2])
        rows = sc.score(GOOD + [no, trace("11:00:40", "press the search mail")], [], [WOKE])
        self.assertIn("1 of 22", rows[2][2])
        self.assertEqual(rows[3][1], sc.FAIL)

    def test_another_move_is_not_asking_again(self):
        self.assertFalse(sc._same("My move is E6.", "My move is H2."))
        self.assertTrue(sc._same("My move is H2.", "H2."))

    def test_hang_ups(self):
        def closed(quiet, why="silence after 'x'", back=None):
            lines = [f"2026-12-25 10:00:10 [live] closing on silence: speech last heard {quiet} s before, mic open 9.0 s",
                     f"2026-12-25 10:00:10 [live] conversation over ({why})"]
            return sc.hang_ups(lines + ([WOKE.replace("10:00:00", back)] if back else []), 30.0)
        self.assertEqual(len(closed(0.2)), 1)  # you were talking
        self.assertEqual(len(closed(16.3, back="10:00:13")), 1)
        self.assertEqual(len(closed(16.3, back="10:05:00")), 0)
        self.assertEqual(len(closed(36.0, back="10:00:13")), 0)  # he waited as long as he promised
        self.assertEqual(len(closed(5.0, "you said goodbye: 'x'", back="10:00:13")), 1)  # it was no goodbye
        self.assertEqual(len(closed(5.0, "stopped", back="10:00:13")), 0)


class RealEvening(unittest.TestCase):
    def test_the_evening_fails_and_this_code_does_better(self):
        old, new = scorecard_replay.cards()
        self.assertEqual([row[1] for row in old], [sc.FAIL] * 4)
        counts = [[int("".join(c for c in row[2].split(" in ")[0].split(" of ")[0] if c.isdigit())) for row in card] for card in (old, new)]
        self.assertEqual(counts[0][0], 4)  # the four times you were cut off
        self.assertEqual(counts[1][0], 0)
        self.assertTrue(all(now < before for before, now in zip(*counts)), counts)


class TenPoints(unittest.TestCase):
    CLEAN = sc.score(GOOD, [], [WOKE])

    def checks(self, **missed):
        return [{"point": n, "what": "A check.", "tried": 9, "missed": missed.get(f"p{n}", [])} for n in range(1, 11)]

    def states(self, *args, **kw):
        return [row[2] for row in sc.points(*args, **kw)]

    def test_what_only_you_can_show_is_unproven_until_you_tried_it(self):
        self.assertEqual(self.states(self.checks(), self.CLEAN), [sc.UNPROVEN] * 9 + [sc.PASS])
        seen = {str(n): "27 Dec 2026" for n in range(1, 11)}
        self.assertEqual(self.states(self.checks(), self.CLEAN, seen), [sc.PASS] * 10)
        self.assertEqual(self.states(self.checks(p6=["x: typed"]), self.CLEAN, seen)[5], sc.FAIL, "a miss wins over what you saw")

    def test_your_logs_can_fail_a_point_but_an_old_evening_cannot(self):
        rows = [(name, sc.FAIL, "9", []) for name, *_ in self.CLEAN]
        self.assertEqual([n for n, state in enumerate(self.states(self.checks(), rows), 1) if state == sc.FAIL], [2, 4, 6])
        self.assertNotIn(sc.FAIL, self.states(self.checks(), rows, replayed=True))

    def test_nothing_tried_is_never_a_pass(self):
        self.assertNotIn(sc.PASS, self.states([], self.CLEAN))
        crashed = self.checks(p3=["this check could not run: KeyError"])
        self.assertEqual(self.states(crashed, self.CLEAN)[9], sc.FAIL)


class MadeUpCases(unittest.TestCase):
    """What holds today for any name, app, move or game must go on holding. (Stops, goodbyes and dropped lines: the Scorecard job.)"""

    def test_nothing_that_works_is_lost(self):
        f = finish_line
        for check in (f.one_voice, f.any_name, f.any_app, f.spoken_moves, f.no_help_against_people, f.any_game, f.asks_first, f.no_false_done):
            with self.subTest(check.__name__):
                cases = list(check(random.Random(1)))
                self.assertGreater(len(cases), 10)
                self.assertEqual([case for case in cases if case[1]], [])


if __name__ == "__main__":
    unittest.main()
