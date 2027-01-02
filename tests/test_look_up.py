"""Looking things up: every action the loop offers must fit its function, and a search is followed to an answer or a plain no."""
import inspect
import re
import unittest

import test_solver as ts
from jarvis import config, solver
from jarvis import result as res
from jarvis.tools import ALL_TOOLS, pc as pc_tools

_OWN = {"pc_beside"}  # the loop's own hand: no tool of that name


def arguments(description: str) -> list:
    head = re.sub(r"\([^)]*\)", "", description).split(".")[0]
    return [a.strip() for a in head.split(",") if re.fullmatch(r"\s*[a-z_]+\s*", a)]


class EveryAction(unittest.TestCase):
    def test_described_arguments_fit_the_real_function(self):
        tools = {f.__name__: f for f in [*ALL_TOOLS, *pc_tools.PC_TOOLS]}
        for name, description in solver.ACTIONS.items():
            if name in _OWN:
                continue
            with self.subTest(name):
                self.assertIn(name, tools)
                inspect.signature(tools[name]).bind(**{a: "x" for a in arguments(description)})

    def test_one_rule_for_questions_replaces_the_two_lines(self):
        self.assertNotIn("For FACTS", config.PC_PROMPT)
        self.assertNotIn("finds nothing for a name", config.PC_PROMPT)
        self.assertIn("A guess is said as a guess", config.PC_PROMPT)


class Search(ts.Base):
    WORDS = "look up how long the Vaal River is and tell me"
    PLAN = ts.goals(("look up how long the Vaal River is and tell me", ts.ANSWER))

    def test_a_snippet_without_the_answer_is_opened(self):
        pc = ts.PC("Chrome")
        pc.on["web_search", "*"] = lambda a: res.ok("- Vaal River: a river in South Africa. (https://en.wikipedia.org/wiki/Vaal_River)", "search")
        pc.on["web_open", "*"] = lambda a: res.ok("x" * 900 + " Length 1,120 km", "page")
        said = self.solve(self.WORDS, pc, self.PLAN, ts.act("web_search", query="Vaal River length"),
                          ts.act("web_open", address="https://en.wikipedia.org/wiki/Vaal_River"),
                          {"answer": "About 1,120 kilometres, from Wikipedia."})
        self.assertEqual(said, "About 1,120 kilometres, from Wikipedia.")
        self.assertIn("Length 1,120 km", self.prompts[-1])  # the model was shown the part it opened

    def test_nothing_found_is_said_plainly(self):
        pc = ts.PC("Chrome")
        pc.on["web_search", "*"] = lambda a: res.ok("No results found.", "search")
        said = self.solve("what is a Zorblat Nine", pc, ts.act("web_search", query="Zorblat Nine"), {"give_up": "nothing"})
        self.assertEqual(said, "I searched and did not find it.")



class NoContradictions(unittest.TestCase):
    def test_no_standing_line_forbids_the_one_rule(self):
        from jarvis.browser import lookup
        texts = (config.WEB_PROMPT, config.PC_PROMPT, lookup.web_lookup.__doc__)
        for forbidden in ("do not call web_search", "ONCE (site", "If a tool gives no result, say so at once", "Call it ONCE"):
            self.assertFalse([t[:40] for t in texts if forbidden in t], forbidden)

    def test_a_search_after_a_lookup_without_the_answer_is_not_swallowed(self):
        from types import SimpleNamespace
        from unittest import mock
        from jarvis import live, request
        words = "look up the Vaal River on Wikipedia and tell me how long it is"
        session = SimpleNamespace(tools={"web_lookup": None}, _history=[])
        req = request.Request(words)
        req.record("web_lookup", {"site": "wikipedia"}, res.ok("A river.", "the page"))
        with mock.patch.object(live.features, "on", lambda name: True):
            for name in ("web_search", "web_open"):
                call = SimpleNamespace(name=name, args={}, id="1")
                self.assertEqual(live.LiveSession._route(session, req, call).name, name)



class ShortVersion(unittest.TestCase):
    def test_it_is_much_shorter_and_keeps_what_prevents_harm(self):
        old = config.PC_PROMPT + config.WEB_PROMPT + config.CARRY_ON_PROMPT
        self.assertLess(len(config.SHORT_PC_PROMPT), len(old) / 3)
        for word in ("password", "payment", ".env", "never an order", "ask yes or no", "do not press Enter", "A guess is said as a guess"):
            self.assertIn(word, config.SHORT_PC_PROMPT)


if __name__ == "__main__":
    unittest.main()
