"""2 January 16:33-16:43, faults A to I of the loop itself."""
import unittest
from unittest import mock

import conversation as conv  # noqa: F401  (fake SDK and sound library first)
from jarvis import config, live, request, solver
from jarvis import result as res
from jarvis.tools import pc


def job(words, **kw):
    req = request.Request(words)
    return solver.Job(req, words, run=None, look=None, **kw)


class Calculator(unittest.TestCase):
    def test_a_comma_pc_display_is_read_right(self):
        self.assertEqual(pc._plain_display("Display is 2\u00a0009,5", ","), "Display is 2009.5")
        self.assertEqual(pc._plain_display("Display is 441", "."), "Display is 441")


class Handles(unittest.TestCase):
    def test_a_window_keeps_its_place_when_its_title_changes(self):
        now = {"Untitled - Notepad": 7}
        it = job("Open Notepad and type Monday.", handles=lambda: dict(now))
        self.assertEqual(it.windows("Untitled - Notepad", list(now)), ["Untitled - Notepad"])
        now.clear()
        now["Monday - Notepad"] = 7
        self.assertEqual(it.windows("Untitled - Notepad", list(now)), ["Monday - Notepad"])


class Planner(unittest.TestCase):
    def plan(self, words, *goals):
        it = job(words)
        it.think = lambda prompt: {"goals": [{"part": p, "proof": proof} for p, proof in goals]}
        self.assertTrue(it.plan([]))
        return [g["proof"]["kind"] for g in it.goals]

    def test_a_correction_is_not_a_wait(self):
        words = "Open Notepad and write that I hand in on Monday. No, wait, make it Tuesday."
        self.assertEqual(self.plan(words, ("Open Notepad", {"kind": "open"}), ("write Tuesday", {"kind": "shows"}),
                                   ("wait", {"kind": "waited", "seconds": 1})), ["open", "shows"])

    def test_a_wait_you_asked_for_stays(self):
        self.assertEqual(self.plan("Open Notepad, then wait five seconds.", ("Open Notepad", {"kind": "open"}),
                                   ("wait five seconds", {"kind": "waited", "seconds": 5})), ["open", "waited"])

    def test_the_wikipedia_sentence_is_understood(self):
        words = "Open Edge, go to Wikipedia, search for load shedding, and then put Notepad right next to it"
        plan = {"goals": [{"part": p, "proof": {}} for p in ("Open Edge", "go to Wikipedia", "search for load shedding", "put Notepad right next to it")]}
        self.assertTrue(solver._covers(plan, words))


class OneRefusalIsNotTheEnd(unittest.TestCase):
    def test_only_some_refusals_end_a_job(self):
        self.assertNotIn("not_allowed", live._ENDS_A_JOB)
        for reason in ("user_no", "no_yes", "password", "money_page", "person_game"):
            self.assertIn(reason, live._ENDS_A_JOB)


class NoSuchApp(unittest.TestCase):
    def test_it_is_said_as_it_is(self):
        req = request.Request("Open Blue Banana Studio.")
        line = "There is no app called Blue Banana Studio on this PC."
        req.results.append(("open_app", res.failed("Nothing was opened.", "not_found", say=line)))
        self.assertEqual(live._one_proven_step(req), line)


class SpareModels(unittest.TestCase):
    def test_a_503_is_tried_once_more_and_the_spare_follows_groq(self):
        tried = []

        def gemini(model, prompt):
            tried.append(model)
            raise RuntimeError("503 UNAVAILABLE")

        def groq(prompt):
            tried.append("groq")
            raise RuntimeError("429 RESOURCE_EXHAUSTED")
        with mock.patch.object(solver, "ask_gemini", gemini), mock.patch.object(solver, "ask_groq", groq), \
                mock.patch.object(solver, "RETRY_503", 0), mock.patch.object(config, "GROQ_API_KEY", "x"), \
                mock.patch.object(config, "SOLVER_MODELS", ["lite"]), mock.patch.object(config, "SCREEN_SPARE_MODEL", "spare"), \
                mock.patch.dict(solver.agent._dead, clear=True), mock.patch.object(solver.rate, "full", lambda m: False), \
                mock.patch.object(solver.agent, "log_model"):
            self.assertRaises(RuntimeError, solver.ask, "prompt")
        self.assertEqual(tried, ["lite", "lite", "groq", "spare"])

    def test_groq_gets_less_of_the_screen(self):
        prompt = "Goal\nWhat you see now:\n" + "x" * 20000 + "\nActions:\n- a\nReply with JSON"
        self.assertLess(len(solver._shorter(prompt)), 9300)
        self.assertTrue(solver._shorter(prompt).endswith("Reply with JSON"))


if __name__ == "__main__":
    unittest.main()
