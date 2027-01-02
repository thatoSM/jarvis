"""The one-loop solver (issue 209), with a pretend PC and a scripted model.

WHAT THIS PROVES: what the loop does with a model's replies: the order, the refusals, and that nothing is said which was not
proven. It does NOT prove that a free model chooses the right steps: that needs real Google (jobs measured later)."""
import asyncio
import json
import random
import re
import time
import unittest
from unittest import mock

import test_live_race as race
from jarvis import claims, config, confirm, live, request, solver, stopflag
from jarvis import result as res
from jarvis.browser import agent


class PC:
    """Windows by title, each with its named controls and some text."""

    def __init__(self, *titles):
        self.windows = {t: [] for t in titles}
        self.front = titles[0] if titles else ""
        self.on, self.ran, self.text = {}, [], {}

    def look(self, window=""):
        front = self.front
        return front, list(self.windows), res.ok(" | ".join(self.windows.get(front, [])) + " " + self.text.get(front, ""), "read")

    def run(self, name, args):
        self.ran.append((name, args))
        handler = self.on.get((name, str(next(iter(args.values()), "")))) or self.on.get((name, "*"))
        result = handler(args) if handler else res.failed("nothing happened", "no_change")
        if res.of(result).status == res.OK and name != "open_app" and self.front:  # the screen shows what was done
            self.text[self.front] = self.text.get(self.front, "") + " " + " ".join(map(str, args.values()))
        return result

    def opens(self, title, *controls):
        def done(args):
            self.windows[title], self.front = list(controls), title
            return res.ok("Opened.", "its window is in front")
        return done

    def closes(self, title):
        def done(args):
            self.windows.pop(title, None)
            self.front = next(iter(self.windows), "")
            return res.ok("Pressed.", "the window is gone")
        return done

    def works(self, text="Done."):
        return lambda args: res.ok(text, "the screen changed")


def goals(*parts, skip=()):
    return {"goals": [{"part": p, "proof": proof} for p, proof in parts], "skip": list(skip)}


def act(name, **args):
    return {"action": name, "args": args}


def opened(name):
    return {"kind": "open", "name": name}


def gone(name):
    return {"kind": "gone", "name": name}


def did(action, value):
    return {"kind": "shows", "text": value}


ANSWER = {"kind": "answer"}


class Base(unittest.TestCase):
    def setUp(self):
        stopflag.clear()
        self.addCleanup(stopflag.clear)

    def solve(self, words, pc, *replies):
        self.replies, self.prompts = list(replies), []

        def model(prompt):
            self.prompts.append(prompt)
            reply = self.replies.pop(0) if self.replies else {"give_up": "no more ideas"}
            return json.dumps(reply)
        self.job = solver.Job(request.Request(words), words, pc.run, pc.look, model=model)
        return self.job.solve()


class ReportedJobs(Base):
    def test_close_jarvis_app_is_not_done_by_bringing_it_forward(self):
        pc = PC("Jarvis", "Chrome")
        pc.on["open_app", "Jarvis"] = pc.opens("Jarvis")
        pc.on["pc_press", "alt+f4"] = pc.closes("Jarvis")
        said = self.solve("Close Jarvis app", pc, goals(("Close Jarvis app", gone("Jarvis"))),
                          act("open_app", app_name="Jarvis"), act("pc_press", keys="alt+f4", target="Jarvis"))
        self.assertEqual(said, "Jarvis is closed.")
        self.assertNotIn("Jarvis", pc.windows)

    def test_open_type_then_close_notepad(self):
        pc = PC("Chrome")
        pc.on["open_app", "notepad"] = pc.opens("Untitled - Notepad")
        pc.on["pc_type_window", "Notepad"] = pc.works()
        pc.on["pc_press", "alt+f4"] = pc.closes("Untitled - Notepad")
        said = self.solve("Open Notepad and type my name, then close Notepad", pc,
                          goals(("Open Notepad", opened("Notepad")), ("and type my name", did("pc_type_window", "Sam")),
                                ("then close Notepad", gone("Notepad"))),
                          act("open_app", app_name="notepad"), act("pc_type_window", window="Notepad", text="Sam"),
                          act("pc_press", keys="alt+f4", target="Notepad"))
        self.assertEqual(said, "Notepad is open. Untitled - Notepad shows Sam. Notepad is closed.")

    def test_a_button_in_an_app_with_no_readable_controls(self):
        pc = PC("Canvas Game Maker")
        pc.on["pc_use", "Start"] = pc.works()
        said = self.solve("click Start", pc, goals(("click Start", did("pc_use", "Start"))),
                          act("pc_use", control="Start", text="", target="Canvas Game Maker"))
        self.assertEqual(said, "Canvas Game Maker shows Start.")
        self.assertNotIn("open_website", [n for n, _a in pc.ran])

    def test_best_move_is_not_answered_without_looking(self):
        pc = PC("Some chess program")
        pc.look = lambda window="": ("Some chess program", ["Some chess program"], res.failed("could not read", "no_screen"))
        pc.on["stockfish", "*"] = lambda args: res.ok("Knight to f3.", "the engine", say="Knight to f3.")
        said = self.solve("what is the best move", pc, {"answer": "There is no board."}, act("stockfish", move="", side=""),
                          {"answer": "Play knight to f3."})
        self.assertEqual(said, "Play knight to f3.")

    def test_a_slow_launcher_is_waited_for(self):
        pc = PC("Desktop")
        pc.on["open_app", "launcher"] = lambda a: res.unconfirmed("no window yet", "not_shown")
        pc.on["pc_wait_for", "Play"] = pc.opens("Big Launcher", "Play")
        said = self.solve("open the launcher", pc, goals(("open the launcher", opened("Launcher"))),
                          act("open_app", app_name="launcher"), act("pc_wait_for", text="Play", window="", seconds=10))
        self.assertEqual(said, "Launcher is open.")

    def test_the_move_list_is_given_to_the_model_as_text(self):
        pc = PC("A chess page")
        pc.text["A chess page"] = "1. e4 e5 2. Nf3 Nc6"
        said = self.solve("what was the last move", pc, {"answer": "Black played knight to c6."})
        self.assertIn("1. e4 e5 2. Nf3 Nc6", self.prompts[0])
        self.assertEqual(said, "Black played knight to c6.")


class NewJobs(Base):
    """Apps with no rule of their own."""

    def test_already_closed_things_are_not_claimed(self):
        said = self.solve("close Zorp", PC("Chrome"), goals(("close Zorp", gone("Zorp"))), {"give_up": "not there"})
        self.assertEqual(said, "I found no window for “close Zorp”, so I closed nothing.")

    def test_already_open_is_success_with_no_action(self):
        pc = PC("Quill - draft")
        self.assertEqual(self.solve("open Quill", pc, goals(("open Quill", opened("Quill")))), "Quill is open.")
        self.assertEqual(pc.ran, [])

    def test_first_way_fails_and_another_works(self):
        pc = PC("Zorp Studio")
        pc.on["pc_press", "ctrl+e"] = pc.works()
        said = self.solve("click Export", pc, goals(("click Export", did("pc_press", "ctrl+e"))),
                          act("pc_use", control="Export", target="Zorp Studio"), act("pc_press", keys="ctrl+e", target="Zorp Studio"))
        self.assertEqual(said, "Zorp Studio shows ctrl+e.")

    def test_the_same_press_is_never_made_twice(self):
        pc = PC("Zorp Studio")
        press = act("pc_use", control="Export", target="Zorp Studio")
        said = self.solve("click Export", pc, goals(("click Export", did("pc_use", "Export"))), press, press, press)
        self.assertEqual(len(pc.ran), 1)
        self.assertEqual(said, "I could not finish this: click Export.")

    def test_the_models_own_done_is_not_proof(self):
        said = self.solve("open Quill", PC("Chrome"), goals(("open Quill", opened("Quill"))),
                          {"answer": "Quill is open now."}, {"answer": "Done!"}, {"give_up": "x"})
        self.assertEqual(said, "I could not finish this: open Quill.")

    def test_another_control_than_the_one_asked_for_proves_nothing(self):
        pc = PC("Zorp Studio")
        pc.on["pc_use", "Help"] = pc.works()
        said = self.solve("click Export", pc, goals(("click Export", did("pc_use", "Export"))),
                          act("pc_use", control="Help", target="Zorp Studio"))
        self.assertEqual(said, "I could not finish this: click Export.")

    def test_bringing_a_window_forward_can_not_be_named_as_proof(self):
        pc = PC("Jarvis")
        pc.on["open_app", "Jarvis"] = pc.opens("Jarvis")
        said = self.solve("close Jarvis", pc, goals(("close Jarvis", did("open_app", "Jarvis"))), act("open_app", app_name="Jarvis"))
        self.assertEqual(said, "I could not finish this: close Jarvis.")

    def test_a_dropped_then_part_is_noticed(self):
        short = goals(("open Quill", opened("Quill")))
        said = self.solve("open Quill then close Zorp", PC("Zorp", "Quill"), short, short)
        self.assertEqual(said, solver.NOT_UNDERSTOOD)

    def test_a_long_part_cannot_be_skipped(self):
        dropped = goals(("open Quill", opened("Quill")), skip=("then close the Zorp window",))
        self.assertEqual(self.solve("open Quill then close the Zorp window", PC("Quill"), dropped, dropped), solver.NOT_UNDERSTOOD)

    def test_a_question_only_looks(self):
        pc = PC("Inbox - Mailer")
        pc.on["pc_read_screen", "*"] = lambda a: res.ok("Three unread.", "seen")
        said = self.solve("what does this say", pc, act("pc_press", keys="delete", target="Mailer"),
                          act("open_app", app_name="mailer"), act("pc_read_screen", question="x"), {"answer": "Three unread."})
        self.assertEqual([n for n, _a in pc.ran], ["pc_read_screen"])
        self.assertEqual(said, "Three unread.")
        self.assertNotIn("open_app", self.prompts[0])

    def test_find_out_first_then_act(self):
        pc = PC("Settings")
        pc.on["web_lookup", "*"] = lambda a: res.ok("The newest version is 4.2.", "a page", say="The newest is 4.2.")
        pc.on["pc_type_window", "Notes"] = pc.works()
        pc.windows["Notes"] = []
        said = self.solve("look up the newest version and write it in Notes", pc,
                          goals(("look up the newest version", did("web_lookup", "version")),
                                ("and write it in Notes", did("pc_type_window", "4.2"))),
                          act("web_lookup", question="newest version"), act("pc_type_window", window="Notes", text="4.2"))
        self.assertEqual(said, "Settings shows version. Settings shows 4.2.")

    def test_half_done_says_which_half(self):
        pc = PC("Desktop")
        pc.on["open_app", "quill"] = pc.opens("Quill")
        said = self.solve("open Quill then click Sync", pc, goals(("open Quill", opened("Quill")), ("then click Sync", did("pc_use", "Sync"))),
                          act("open_app", app_name="quill"), {"give_up": "there is no Sync"})
        self.assertEqual(said, "Quill is open. I could not finish this: then click Sync.")

    def test_a_no_from_you_ends_it(self):
        pc = PC("Mailer")
        pc.on["pc_use", "Send"] = lambda a: res.refused("You said no.", "user_no", "I did not send it.")
        req_said = []

        def run(name, args):
            value = pc.run(name, args)
            self.job.req.record(name, args, value)
            return value
        with mock.patch.object(solver.Job, "__init__", _with_run(run)):
            req_said = self.solve("click Send", pc, goals(("click Send", did("pc_use", "Send"))), act("pc_use", control="Send", target="Mailer"),
                                  act("pc_press", keys="ctrl+enter", target="Mailer"))
        self.assertEqual((req_said, [n for n, _a in pc.ran]), ("I did not send it.", ["pc_use"]))

    def test_unchecked_is_said_as_unconfirmed(self):
        pc = PC("Player")
        pc.on["pc_press", "space"] = pc.works()
        said = self.solve("press play", pc, goals(("press play", {"kind": "unchecked"})),
                          act("pc_press", keys="space", target="Player"), {"answer": "It is playing."})
        self.assertEqual(said, "I did this, but could not confirm it: press play.")

    def test_it_stops_at_the_step_limit(self):
        pc = PC("Zorp")
        with mock.patch.object(config, "SOLVER_STEPS", 3):
            self.solve("click Export", pc, goals(("click Export", did("pc_use", "Export"))),
                       *[act("pc_scroll", direction="down", target="Zorp")] * 9)
        self.assertEqual(len(pc.ran), 3)

    def test_google_busy_is_said_plainly(self):
        def busy(prompt):
            raise RuntimeError("no free model answered: 503 UNAVAILABLE")
        pc = PC("Zorp")
        job = solver.Job(request.Request("click Export"), "click Export", pc.run, pc.look, model=busy)
        self.assertEqual(job.solve(), solver.BUSY)

    def test_stop_cuts_a_slow_model_call_within_a_second(self):
        def slow(prompt):
            stopflag.request_stop("you said stop")
            time.sleep(3)
            return "{}"
        pc = PC("Zorp")
        job = solver.Job(request.Request("click Export"), "click Export", pc.run, pc.look, model=slow)
        began = time.monotonic()
        self.assertEqual(job.solve(), "")
        self.assertLess(time.monotonic() - began, 1.0)


def _with_run(run):
    original = solver.Job.__init__

    def init(job, req, words, _run, look, **kw):
        original(job, req, words, run, look, **kw)
    return init


# 30 December 13:18, as his log has it
BY_PROGRAM = res.failed("Duolingo has no window: it is a background process.", "failed")
TITLE = "Duolingo - The world's most popular way to learn"


class Duolingo(Base):
    """A store app: closing by program finds no window, although one is in front. No rule for it: the loop looks and uses
    the window's own button."""

    def test_the_failed_way_is_shown_and_the_window_is_closed_by_its_own_button(self):
        pc = PC(TITLE)
        pc.windows[TITLE] = ["Minimize", "Maximize", "Close"]
        pc.on["pc_use", "Close"] = pc.closes(TITLE)
        req = request.Request("Close Duolingo.")
        req.record("system_action", {"action": "close_program", "target": "Duolingo"}, BY_PROGRAM)
        replies = [goals(("Close Duolingo.", gone("Duolingo"))), act("pc_use", control="Close", text="", target="Duolingo")]
        prompts = []

        def model(prompt):
            prompts.append(prompt)
            return json.dumps(replies.pop(0))
        said = solver.Job(req, req.words, pc.run, pc.look, model=model).solve()
        self.assertEqual(said, "Duolingo is closed.")
        self.assertIn("already tried: system_action", prompts[1])
        self.assertIn("Close", prompts[1].split("What you see now")[1])
        self.assertEqual([n for n, _a in pc.ran], ["pc_use"])


# 30 December 13:19: he had the page open and a search ran in another window
PAGE = "Wikipedia - Google Chrome"


class SamePage(Base):
    """No rule for the site: what you asked for must show on the page in front of you."""

    def looked_up_elsewhere(self):
        req = request.Request("Search about GTA.")
        req.record("web_lookup", {"site": "wikipedia.org", "search": "Grand Theft Auto"}, res.ok("Grand Theft Auto is ...", "read"))
        return req

    def test_a_lookup_somewhere_else_is_not_proof_when_a_page_is_in_front(self):
        req = self.looked_up_elsewhere()
        self.assertTrue(solver.not_proven(req, req.words, "Grand Theft Auto is ...", False))

    def test_the_search_is_done_in_the_page_in_front(self):
        pc = PC(PAGE)
        pc.windows[PAGE] = ["Search Wikipedia"]
        pc.on["pc_use", "Search Wikipedia"] = pc.works()

        def enter(args):
            pc.windows = {"Grand Theft Auto - Wikipedia - Google Chrome": []}
            pc.front = next(iter(pc.windows))
            return res.ok("Pressed.", "the screen changed")
        pc.on["pc_press", "enter"] = enter
        req = self.looked_up_elsewhere()
        replies = [goals(("Search about GTA.", {"kind": "page", "text": "Grand Theft Auto"})),
                   act("pc_use", control="Search Wikipedia", text="GTA", target="Wikipedia"), act("pc_press", keys="enter", target="Wikipedia")]
        said = solver.Job(req, req.words, pc.run, pc.look, model=lambda p: json.dumps(replies.pop(0))).solve()
        self.assertEqual(said, "The window in front now shows Grand Theft Auto - Wikipedia - Google Chrome.")
        self.assertEqual([n for n, _a in pc.ran], ["pc_use", "pc_press"])

    def test_a_title_that_was_there_before_proves_nothing(self):
        pc = PC(PAGE)
        said = self.solve("search about GTA", pc, goals(("search about GTA", {"kind": "page", "text": "Wikipedia"})),
                          {"give_up": "no box"})
        self.assertEqual(said, "I could not finish this: search about GTA.")


class AfterTheFastWay(Base):
    """31 December: closed before the rest, or "closed" said while it stands. No rule: the loop looks again."""

    def closed_once(self, words):
        req = request.Request(words)
        req.record("system_action", {"action": "close_program", "target": "Notepad"}, res.ok("Closed.", "gone"))
        return req

    def job(self, req, pc, *replies):
        replies = list(replies)
        return solver.Job(req, req.words, pc.run, pc.look, model=lambda p: json.dumps(replies.pop(0))).solve()

    def test_gone_means_gone_now_and_then_nothing_is_said(self):
        pc = PC("Calculator")
        req = self.closed_once("close Notepad")
        self.assertTrue(solver.not_proven(req, req.words, "Closed.", False))
        self.assertEqual(self.job(req, pc, goals(("close Notepad", {"kind": "gone", "name": "Notepad"}))), "")
        self.assertEqual(pc.ran, [])

    def test_a_window_back_after_the_close_is_closed(self):
        pc = PC("Untitled - Notepad")
        pc.on["pc_press", "alt+f4"] = pc.closes("Untitled - Notepad")
        said = self.job(self.closed_once("close Notepad"), pc, goals(("close Notepad", {"kind": "gone", "name": "Notepad"})),
                        act("pc_press", keys="alt+f4", target="Notepad"))
        self.assertEqual(said, "Notepad is closed.")

    def test_the_two_old_checks_are_off_with_the_solver(self):
        words = "Open Notepad and type my name, then close Notepad."
        args = {"action": "close_program", "target": "notepad"}
        for on, blocked in ((False, True), (True, False)):
            with mock.patch.object(config, "SOLVER", on):
                self.assertEqual(request.Request(words).gave_up("system_action", args) is not None, blocked)
        with mock.patch.object(claims.winfocus, "windows", return_value=[(1, "Untitled - Notepad")]):
            for on, kind in ((False, "there"), (True, "")):
                with mock.patch.object(config, "SOLVER", on):
                    req = request.Request("close Notepad")
                    req.record("system_action", {"action": "close_program", "target": "calculator"}, res.ok("Closed.", "gone"))
                    self.assertEqual(claims.unproven(req, "I closed Notepad."), kind)


class Models(unittest.TestCase):
    def test_a_busy_gemini_hands_the_step_to_groq(self):
        def busy(model, prompt):
            raise TimeoutError("timed out")
        with mock.patch.dict(agent._dead, clear=True), mock.patch.object(solver, "ask_gemini", busy), \
                mock.patch.object(solver, "ask_groq", lambda p: "{}"), mock.patch.object(config, "GROQ_API_KEY", "x"):
            self.assertEqual(solver.ask("step"), "{}")

    def test_flash_lite_is_the_model(self):
        self.assertEqual(config.SOLVER_MODELS[0], "gemini-3.5-flash-lite")

    def test_it_is_on_unless_switched_off(self):
        import os
        import subprocess
        import sys
        ask = [sys.executable, "-c", "from jarvis import config; print(config.SOLVER)"]
        env = {k: v for k, v in os.environ.items() if k != "SOLVER"}
        for extra, expected in (({}, "True"), ({"SOLVER": "0"}, "False")):
            out = subprocess.run(ask, cwd=config.ROOT, env=env | extra, capture_output=True, text=True, timeout=60).stdout
            self.assertEqual(out.split()[-1], expected)


class InTheLiveConversation(race.Race):
    def turn(self, words, *results):
        self.c.user_text = words
        self.c.request = req = request.Request(words)
        for name, args, result in results:
            req.record(name, args, result)
        req.calls = req.calls or []
        self.c.job_started = self.t
        return req

    def brought_forward(self):
        return self.turn("Close Jarvis app", ("open_app", {"app_name": "Jarvis"}, res.ok("Jarvis was already open.", "in front")))

    def test_off_nothing_changes(self):
        self.brought_forward()
        self.assertIsNone(self.s._try_another(self.c, "It is in focus."))

    def test_on_a_close_that_only_brought_it_forward_is_taken_over(self):
        self.brought_forward()
        with mock.patch.object(config, "SOLVER", True):
            self.assertEqual(self.s._try_another(self.c, "It is in focus.")[0], live._SOLVE)

    def test_on_even_a_job_that_reported_ok_is_looked_at(self):
        self.turn("open Notepad", ("open_app", {"app_name": "notepad"}, res.ok("Opened.", "in front")))
        with mock.patch.object(config, "SOLVER", True):
            self.assertEqual(self.s._try_another(self.c, "Opened.")[0], live._SOLVE)

    def test_on_a_failed_close_is_taken_over_even_when_he_ends_with_a_question(self):
        self.turn("Close Duolingo.", ("system_action", {"action": "close_program", "target": "Duolingo"}, BY_PROGRAM))
        with mock.patch.object(config, "SOLVER", True):
            owed = self.s._try_another(self.c, "Duolingo is running as a background process. Shall I stop it?")
        self.assertEqual(owed[0], live._SOLVE)

    def test_on_your_no_is_never_tried_again(self):
        self.turn("close Jarvis", ("pc_press", {"keys": "alt+f4"}, res.refused("You said no.", "user_no")))
        with mock.patch.object(config, "SOLVER", True):
            self.assertIsNone(self.s._try_another(self.c, "I did not."))

    def test_the_job_is_worked_and_only_the_proof_is_said(self):
        req = self.brought_forward()
        pc = PC("Jarvis")
        replies = [goals(("Close Jarvis app", gone("Jarvis"))), act("pc_press", keys="alt+f4", target="Jarvis")]
        self.s.tools = {"pc_press": lambda **kw: pc.closes("Jarvis")(kw)}
        heard = []
        with mock.patch.object(solver.Job.__init__, "__defaults__", (lambda p: json.dumps(replies.pop(0)), lambda: False, time.monotonic)), \
                mock.patch("jarvis.tools.pc.look_named", pc.look), mock.patch.object(self.s, "_have_said", lambda convo, line: heard.append(line)):
            asyncio.run(self.s._solve_for_him(self.p, self.c, req.words, lambda *_: None))
        self.assertEqual(heard, ["Jarvis is closed."])
        self.assertFalse(self.c.answering_here)
        self.assertTrue(req.final)


for name in [n for n in dir(race.Race) if n.startswith("test_")]:
    setattr(InTheLiveConversation, name, None)  # those run in their own file


if __name__ == "__main__":
    unittest.main()


# 31 December, run 52953743880: the runner's own window, as it stood open
RUNNER = "C:\\ProgramData\\GitHub\\HostedComputeAgent\\hosted-compute-agent"
THEN = "Open the calculator. When it's ready, work out 7 * 8 in it, then close Notepad."


class Grounded(Base):
    """The model never chooses what may be touched: your words and this request do."""

    def job(self, req, pc, *replies):
        replies, self.calls = list(replies), []

        def model(prompt):
            self.calls.append(prompt)
            return json.dumps(replies.pop(0) if replies else {"give_up": "no more"})
        return solver.Job(req, req.words, pc.run, pc.look, model=model).solve()

    def after(self, words, *steps):
        req = request.Request(words)
        for name, args, result in steps:
            req.record(name, args, result)
        return req

    def do_then_close(self):
        return self.after(THEN, ("open_app", {"app_name": "calculator"}, res.ok("It was open.", "in front")),
                          ("pc_type_window", {"window": "Calculator", "text": "7*8="}, res.ok("Calculator shows 56.", "read")),
                          ("system_action", {"action": "close_program", "target": "notepad.exe"}, res.ok("Closed it.", "gone")))

    def test_a_finished_job_is_looked_at_and_nothing_is_pressed(self):
        for others in ((), (RUNNER,), (RUNNER, "Jarvis bar", "Downloads - File Explorer", "Riot Client")):
            pc = PC("Calculator", *others)
            pc.text["Calculator"] = "Display is 56"
            plan = goals(("Open the calculator.", opened("Calculator")),
                         ("When it's ready, work out 7 * 8 in it,", {"kind": "shows", "window": "Calculator", "text": "56"}),
                         ("then close Notepad.", gone("Notepad")))
            self.assertEqual(self.job(self.do_then_close(), pc, plan), "")
            self.assertEqual((pc.ran, len(self.calls)), ([], 1), others)

    def test_the_bar_is_not_the_app_that_was_closed(self):
        req = self.after("Close Jarvis app.", ("system_action", {"action": "close_program", "target": "Jarvis"}, res.ok("Closed.", "gone")))
        pc = PC("Jarvis bar", RUNNER)
        self.assertEqual(self.job(req, pc, goals(("Close Jarvis app.", gone("Jarvis"))),
                                  act("pc_press", keys="alt+f4", target="Jarvis bar")), "")
        self.assertEqual((pc.ran, self.calls), ([], []))

    def test_a_title_the_model_copied_is_never_closed(self):
        pc = PC("Calculator", RUNNER)
        self.job(request.Request("close Notepad"), pc, goals(("close Notepad", gone(RUNNER))),
                 act("pc_press", keys="alt+f4", target=RUNNER))
        self.assertEqual(pc.ran, [])

    def test_no_window_to_close_is_said_and_nothing_pressed(self):
        pc = PC(RUNNER, "Riot Client")
        said = self.job(request.Request("close Notepad"), pc, goals(("close Notepad", gone("Notepad"))))
        self.assertEqual((said, pc.ran), ("I found no window for “close Notepad”, so I closed nothing.", []))

    def test_what_the_fast_way_typed_is_not_typed_again(self):
        req = self.after("Open Notepad and type my name, then close Notepad.",
                         ("pc_steps", {"steps": "open notepad; window Notepad: Travis; close", "target": "Notepad"},
                          res.failed("Stopped at step 4.", "failed")))
        pc = PC("*Untitled - Notepad", RUNNER)
        pc.text["*Untitled - Notepad"] = "Travis"
        pc.on["pc_press", "alt+f4"] = pc.closes("*Untitled - Notepad")
        said = self.job(req, pc, goals(("Open Notepad", opened("Notepad")), ("and type my name,", did("pc_type_window", "Travis")),
                                       ("then close Notepad.", gone("Notepad"))),
                        act("pc_press", keys="alt+f4", target="Notepad"))
        self.assertEqual([n for n, _a in pc.ran], ["pc_press"])
        self.assertIn("Notepad is closed.", said)

    def test_closing_a_window_of_another_goal_needs_your_yes(self):
        pc = PC("Untitled - Notepad", "Calculator")
        with mock.patch.object(confirm, "permission", return_value=res.refused("no", "user_no", "You said no.")) as asked:
            self.job(request.Request("open Calculator then close Notepad"), pc,
                     goals(("open Calculator", opened("Nothing here")), ("then close Notepad", gone("Notepad"))),
                     act("pc_press", keys="alt+f4", target="Notepad"))
        self.assertEqual((pc.ran, asked.call_count), ([], 1))

    def test_no_made_up_windows_are_ever_closed(self):
        dice = random.Random(1)
        words = "alpha bravo delta kappa sigma tango omega zulu".split()
        for _ in range(300):
            titles = [" - ".join(" ".join(dice.sample(words, dice.randint(1, 2))) for _p in range(dice.randint(1, 2)))
                      for _t in range(5)]
            mine = dice.choice(words)
            req = request.Request(f"close {mine}")
            pc = PC(*titles)
            closed = []
            pc.on["pc_press", "alt+f4"] = lambda a: closed.extend(t for t in pc.windows if solver._matches(a["target"], t)) \
                or res.ok("Pressed.", "gone")
            replies = [goals((req.words, gone(dice.choice(titles))))]
            replies += [act("pc_press", keys="alt+f4", target=dice.choice([*titles, *words, ""])) for _a in range(4)]
            with mock.patch.object(confirm, "permission", return_value=res.refused("no", "user_no", "no")):
                self.job(req, pc, *replies)
            self.assertEqual([t for t in closed if not re.search(rf"\b{mine}\b", t)], [], (req.words, titles))
