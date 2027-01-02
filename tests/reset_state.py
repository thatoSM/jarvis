"""Puts Jarvis's shared state back before EVERY test, so no test can pass or fail because of what an earlier one left behind.
Loaded by tests/test_000_reset.py (the whole set in one Python) and by tests/shard.py (one file per Python)."""
import sys
import unittest


def reset():
    # WHY sys.modules: only what a test has already imported is touched, so this never changes what gets imported, or when
    loaded = sys.modules.get
    if config := loaded("jarvis.config"):
        config.SOLVER = False  # the tests of the path without the solver; the solver's own tests switch it on
        from jarvis import solver
        solver.forget()
    if confirm := loaded("jarvis.confirm"):
        confirm._current = confirm.request.Request()
        confirm._asking, confirm._no_reason, confirm._correction, confirm._second_opinion, confirm._waited = False, None, None, None, 0.0
    if request := loaded("jarvis.request"):
        request._refused.clear()
        request.new_words()
    if echo := loaded("jarvis.echo"):
        echo.heard_himself(False)
    if stopflag := loaded("jarvis.stopflag"):
        stopflag.clear()
    if offline := loaded("jarvis.offline"):
        offline.set_offline(False)
    if pagetext := loaded("jarvis.pagetext"):
        pagetext._seen, pagetext._read = float("-inf"), ""
    if chesspage := loaded("jarvis.chesspage"):
        chesspage._person_page = ("", None)
    if screenread := loaded("jarvis.screenread"):
        screenread._out_until.clear()
    if rate := loaded("jarvis.rate"):
        rate.reset()
    if pc := loaded("jarvis.tools.pc"):
        pc._read = None
    if verify := loaded("jarvis.verify"):
        verify.reset()
    if claims := loaded("jarvis.claims"):
        claims.forget()
    if conversation := loaded("jarvis.conversation"):
        conversation._ended, conversation._judging = False, None


if not getattr(unittest.TestCase, "_jarvis_reset", False):
    _run = unittest.TestCase.run

    def run(self, result=None):
        reset()
        return _run(self, result)

    unittest.TestCase.run, unittest.TestCase._jarvis_reset = run, True
