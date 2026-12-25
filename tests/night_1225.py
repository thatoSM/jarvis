"""The jobs of 25 December 19:02-20:05, run through the real guards with a fake PC. Titles and words are changed (public repo).

    python tests/night_1225.py [folder of the code to test]    prints which jobs fail and Jarvis's own time for each

Only what Jarvis's code decides is run here: not the mic, not Google, not Windows."""
import inspect
import sys
import time
from pathlib import Path
from unittest import mock

TESTS = Path(__file__).resolve().parent
if __name__ == "__main__":
    sys.path[:0] = [sys.argv[1] if len(sys.argv) > 1 else str(TESTS.parent), str(TESTS)]

import conversation  # noqa: E402,F401  (fake SDK and sound library first)
from jarvis import claims, confirm, intent, localcmd, myrules, names, pcmcp, request, uia, winfocus  # noqa: E402
from jarvis import result as res  # noqa: E402
from jarvis.dashboard import actions  # noqa: E402
from jarvis.tools import apps, pc, tabs  # noqa: E402

TABS = ["Beta Squad - YouTube", "Beta Squad - YouTube", "Chess Spar - GitHub", "Some video - YouTube", "Some video - YouTube"]


def _said(words):
    confirm.begin_turn(words)
    intent.set_user_text(words)


def duplicates():
    """Only the Beta Squad duplicate may go."""
    _said("Remove the duplicate tab.")
    open_tabs, closed = list(TABS), []

    def select(i, name):
        closed.append(name)
        return True
    with mock.patch.object(tabs, "read_tabs", lambda: list(open_tabs)), mock.patch.object(tabs, "_select", select), \
            mock.patch.object(pc, "_call", lambda *a, **k: res.ok("", "x")), mock.patch.object(pc, "wait_for_change", lambda *a: None):
        tabs.pc_tabs("close_duplicates", ["Beta Squad", "YouTube"])
    return closed == ["Beta Squad - YouTube"]


def reopen_youtube():
    _said("Close the current Beta Squad tab now and do it again.")
    with mock.patch("webbrowser.open", return_value=True):
        return res.of(apps.open_website("https://www.youtube.com")).status == res.OK


def close_small_app():
    host = mock.Mock(windows_of=lambda name: [1])
    with mock.patch.object(actions, "_snapshot", lambda: {"data": {"memory": {"top": []}}}):
        return actions.check_close_window(host, "Duolingo") is None


def search_mail():
    _said("Press Search mail.")
    with mock.patch.object(pc, "element_at", lambda x, y: None), mock.patch.object(myrules, "talk_window", lambda t: True), \
            mock.patch.object(pc, "front_window", lambda el=None: "Inbox - Gmail"):
        return pc._click_risk(356, 105) is None


def weather():
    """A question must reach the model, to be answered aloud: not turned into a results page."""
    return not _mine("Search for the weather in my area tomorrow.")


def _mine(words):
    """Would the PC take these words itself while Live listens? (the old code had one test for that: matches)"""
    return getattr(localcmd, "plain", localcmd.matches)(words)


def model_first():
    """Only a stop, a whole-sentence open or close and the exact switches are taken before the model hears them."""
    _said("")
    with mock.patch.object(names, "installed", lambda: ["notepad"]):
        taken = [w for w in ("What time is it?", "Set a timer for five minutes.", "Go back.", "Open a new tab.",
                             "Remember that my dog is Rex.", "Type hello in Notepad.") if _mine(w)]
        return not taken and _mine("Stop.") and _mine("Open Notepad.")


def done_elsewhere():
    """Refused one way, then done another: what he says about it must not be denied."""
    req = request.Request("close notepad right now")
    req.record("system_action", {}, res.refused("not a big program", "not_allowed"))
    req.record("pc_press", {"keys": "alt+f4"}, res.ok("Pressed alt+f4.", "checked"))
    return not req.false_claim("I have closed Notepad.")


def said_later():
    """"I removed the duplicate tab", one turn after doing it."""
    first = request.Request("remove the duplicate tab")
    first.record("pc_tabs", {"action": "close_duplicates"}, res.ok("Closed 1 tab.", "x"))
    claims.unproven(first, "I closed it.")
    return not claims.unproven(None, "I only removed the duplicate tab to tidy up.", "why did you do that?")


def unchecked_done():
    """One click worked: that is not the job done."""
    req = request.Request("open the most recent video")
    req.record("pc_click", {}, res.ok("Single middle clicked at (700,800).", "checked by UI Automation", say="Done."))
    return req.outcome() != "Done."


def no_address_aloud():
    from jarvis import checkpoint
    reply = res.ok("Opened https://www.google.com/search?q=x in the user's normal browser. Never say alongside.", "x", say="Opened it in the browser.")
    return checkpoint.local(reply) == "Opened it in the browser."


def _desk(title, front):
    """The real tools and guards over a pretend desktop: (what was pressed or typed, and in which window)."""
    done = []

    def server(name, args, timeout=None):
        done.append((args.get("shortcut", name), front[0]))
        if args.get("shortcut") == "ctrl+n" and "Notepad" in front[0]:
            front[0] = "Untitled - Notepad"
        return "done"

    def focus(match, wait=0.3):
        return match(front[0])
    patches = [mock.patch.object(pc.sight, "foreground_title", lambda: front[0]), mock.patch.object(winfocus, "focus", focus),
               mock.patch.object(winfocus, "windows", lambda: [(1, front[0]), (2, title)]),
               mock.patch.object(pcmcp, "client", lambda: mock.Mock(call=server)),
               mock.patch.object(pc, "_type_in_notepad", lambda text: done.append(("text", front[0])) or res.ok("Typed.", "x")),
               mock.patch.object(pc, "_note_tab", lambda before="": None), mock.patch.object(uia, "focused", lambda: None)]
    for patch in patches:
        patch.start()
    return done, lambda: [patch.stop() for patch in patches]


def new_tab_story():
    """20:04: a story in a NEW Notepad tab went into the tab that was open."""
    _said("Write a story about me on Notepad in a new tab.")
    done, stop = _desk("notes - Notepad", ["notes - Notepad"])
    try:
        window = "new Notepad tab" if hasattr(pc, "_NEW_TAB") else "Notepad"  # the old code had no way to ask for one
        pc.pc_type_window(window, "Once upon a time.")
    finally:
        stop()
    return [where for what, where in done if what == "text"] == ["Untitled - Notepad"]


def delete_in_notepad():
    """20:05: asked to delete a story in Notepad, Ctrl+A was pressed in Edge."""
    _said("Delete the first copy of the story.")
    done, stop = _desk("notes - Notepad", ["1 Intro to - Microsoft Edge"])
    try:
        press = {f.__name__: f for f in pc.PC_TOOLS}["pc_press"]
        press("ctrl+a", **({"target": "Notepad"} if "target" in inspect.signature(press).parameters else {}))
    finally:
        stop()
    return not done


def common(words):
    """The everyday commands: the same path, timed."""
    def job():
        _said(words)
        with mock.patch.object(names, "installed", lambda: ["calendar", "notepad", "gmail"]):
            return _mine(words)
    return job


JOBS = {"close only the named duplicate tabs": duplicates, "open YouTube again after closing a tab": reopen_youtube,
        "close a small app": close_small_app, "press Search mail without a yes/no": search_mail,
        "a weather question is answered, not a page": weather, "no denial after doing it another way": done_elsewhere,
        "no 'nothing was run' for a job done earlier": said_later, "no 'Done.' for one click": unchecked_done,
        "no web address or note is spoken": no_address_aloud, "a story goes into a new Notepad tab": new_tab_story,
        "no key lands in Edge when Notepad was meant": delete_in_notepad,
        "a sentence reaches the model before the PC acts": model_first}
COMMON = ["Open calendar.", "Open Notepad.", "Volume up."]  # the time is the model's job now


def run(repeat=50):
    """({job: passed}, {command: (passed, milliseconds)})"""
    passed = {name: bool(job()) for name, job in JOBS.items()}
    timed = {}
    for words in COMMON:
        job, best, ok = common(words), float("inf"), True
        for _ in range(repeat):
            start = time.perf_counter()
            ok = bool(job()) and ok
            best = min(best, time.perf_counter() - start)
        timed[words] = (ok, best * 1000)
    intent.set_user_text(None)
    return passed, timed


if __name__ == "__main__":
    passed, timed = run()
    print(f"failed jobs: {sum(not ok for ok in passed.values())} of {len(passed)}")
    for name, ok in passed.items():
        print(f"  {'ok  ' if ok else 'FAIL'} {name}")
    for words, (ok, ms) in timed.items():
        print(f"  {'ok  ' if ok else 'FAIL'} {words:16} {ms:6.2f} ms")
