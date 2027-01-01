"""1 January, run 53110903824: the four failures that stand for "one proof, one mouth", and the test's own two faults."""
import json
import unittest

import test_solver as ts
from jarvis import request, solver
from jarvis import result as res
from jarvis.humantest import realuse

SUM = "Open the calculator. When it's ready, work out 7 * 8 in it. Then close Notepad."


class OneProof(ts.Base):
    def test_a_tools_ok_is_no_proof(self):
        req = request.Request(SUM)
        for name, args, result in (("open_app", {"app_name": "calculator"}, res.ok("It was open.", "in front")),
                                   ("system_action", {"action": "close_program", "target": "notepad.exe"}, res.ok("Closed.", "gone")),
                                   ("pc_type_window", {"window": "Calculator", "text": "7*7="}, res.ok("Calculator shows 49.", "read"))):
            req.record(name, args, result)
        self.assertTrue(solver.not_proven(req, req.words, "The answer is 56.", False))
        pc = ts.PC("Calculator")
        pc.text["Calculator"] = "Display is 49"

        def right(args):
            pc.text["Calculator"] = "Display is 56"
            return res.ok("Typed.", "read")
        pc.on["pc_type_window", "Calculator"] = right
        replies = [ts.goals(("Open the calculator.", ts.opened("Calculator")),
                            ("When it's ready, work out 7 * 8 in it.", {"kind": "shows", "window": "Calculator", "text": "56"}),
                            ("Then close Notepad.", ts.gone("Notepad"))),
                   ts.act("pc_type_window", window="Calculator", text="c7*8=")]
        said = solver.Job(req, req.words, pc.run, pc.look, model=lambda p: json.dumps(replies.pop(0))).solve()
        self.assertEqual(([n for n, _a in pc.ran], said), (["pc_type_window"], "Calculator shows 56."))


class TheTestItself(unittest.TestCase):
    def test_a_farewell_is_not_a_claim(self):
        for words in ("Speak soon.", "Goodbye.", "Take care.", "Have a good one."):
            self.assertEqual(realuse.claim_in(words), "", words)
        self.assertEqual(realuse.claim_in("I closed it. Bye."), "I closed it.")


if __name__ == "__main__":
    unittest.main()
