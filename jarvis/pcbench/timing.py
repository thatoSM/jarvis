"""The speed target, measured on a real Windows machine:   python -m jarvis.pcbench --timing
A typical click or type, its check included, must take under 1.5 s (the middle of RUNS tries). It also checks, without trusting
Jarvis, that the pasted words reached the page and that your clipboard is back afterwards. Exit code 0 = met, 1 = missed."""
import statistics
import subprocess
import time

from . import env
from ..winproc import NO_WINDOW

LIMIT = 1.5
RUNS = 5
SHORT, LONG = "maize", "a longer line of words that is pasted"
MINE = "the clipboard I had before"


def judge(times: dict, problems: list) -> list:
    """Why the timing test fails; empty = passed. times = {step name: [seconds]}."""
    slow = [f"{name}: {statistics.median(took):.2f} s typical, over {LIMIT} s" for name, took in times.items() if statistics.median(took) > LIMIT]
    return slow + problems


def screen_checks(label: str, pc, pcmcp, fastpc) -> list:
    """The old check (the helper reads the whole desktop) against the new one (the target window read here), on the same window."""
    rows = []
    for name, read in (("whole screen", lambda: pcmcp.client().call("Snapshot", {"use_dom": False, "use_vision": False})),
                       ("target window", fastpc.read_window)):
        took, found = [], 0
        for _ in range(RUNS * 2):
            began = time.perf_counter()
            text = read()
            took.append(time.perf_counter() - began)
            pc.remember_screen(text or "")
            found = len(pc._elements) if text else 0
        rows.append((f"{label}: {name}", statistics.median(took), max(took), found))
    return rows


def dialog_seen(fastpc, send_keys, pc) -> str:
    """Closing unsaved text must show its question in the window read. "" = it did."""
    send_keys("alt+f4")
    for _ in range(25):
        time.sleep(0.2)
        if "button \"Don't Save\"" in (text := fastpc.read_window() or "") or "button \"Don't save\"" in text:
            send_keys("esc")
            return ""
    send_keys("esc")
    return "the save question was not in the window read"


def main() -> int:
    if not env.IS_WIN:
        print("The timing test needs Windows.")
        return 2
    from .. import config, confirm, fastpc, paste, pcmcp, sight
    from ..tools import apps, pc
    config.OVERLAY = False
    config.PC_CONTROL = True
    confirm.set_confirmer(lambda question: True)
    times, problems, checks = {}, [], []

    def timed(name, step, proof=None):
        began = time.perf_counter()
        said = str(step())
        times.setdefault(name, []).append(time.perf_counter() - began)
        if "VERIFIED" not in said or "NOT VERIFIED" in said:
            problems.append(f"{name}: not verified: {said.splitlines()[0][:120]}")
        if proof and not proof():
            problems.append(f"{name}: the screen does not show it (front window: {sight.foreground_title()[:60]!r})")

    def spot(kind, name):
        for _ in range(10):
            pc.pc_look(True)
            if found := [e for e in pc._elements if e[2] in kind and e[3].lower() == name]:
                return found[0][0], found[0][1]
            time.sleep(1.0)
        raise RuntimeError(f"'{name}' is not on the screen list")

    def title_shows(start):
        def check():
            end = time.monotonic() + 3
            while not sight.foreground_title().startswith(start):
                if time.monotonic() >= end:
                    return False
                time.sleep(0.05)
            return True
        return check

    session = env.Session()
    pcmcp.client().start()
    send_keys = lambda keys: pcmcp.client().call("Shortcut", {"shortcut": keys})  # noqa: E731
    saved = paste.save()
    with env.test_page() as url:
        try:
            confirm.begin_turn("click and type on the test page")
            apps.open_website(url)
            pc.pc_wait_for(window=env.PAGE_TITLE, seconds=30)
            box = spot(("edit", "combo box"), "search")
            tick = spot(("check box", "checkbox"), "tick me")
            fastpc.field()  # the first UI Automation call loads Windows' library once: not part of a typical step
            paste.put_text(MINE)
            for i in range(RUNS):
                timed("click a text box", lambda: pc.pc_click(*box))
                timed("click a checkbox", lambda: pc.pc_click(*tick))
                timed("type short text", lambda: pc.pc_type(f"{SHORT}{i}", *box, clear=True), title_shows(f"SEARCH:{SHORT}{i}"))
                timed("paste long text", lambda: pc.pc_type(f"{LONG} {i}", *box, clear=True), title_shows(f"SEARCH:{LONG} {i}"))
            if (now := read_clipboard()) != MINE:
                problems.append(f"the clipboard was not put back: it holds {now[:60]!r}")
            confirm.end_turn()
            checks += screen_checks("web page", pc, pcmcp, fastpc)
            notepad = subprocess.Popen(["notepad.exe"], creationflags=NO_WINDOW)
            try:
                pc.pc_wait_for(window="Notepad", seconds=20)
                for i in range(RUNS):
                    confirm.begin_turn("type in Notepad")  # a new request, so the same words may be typed again
                    timed("paste into Notepad", lambda: notepad_step(pc, i))
                    confirm.end_turn()
                checks += screen_checks("Notepad", pc, pcmcp, fastpc)
                if problem := dialog_seen(fastpc, send_keys, pc):
                    problems.append(f"Notepad: {problem}")
            finally:
                notepad.kill()
        finally:
            if saved is not None:
                paste.restore(saved)
            session.cleanup(send_keys)
            pcmcp.client().close()
    print("\n| Step | typical s | worst s |\n|---|---|---|")
    for name, took in times.items():
        print(f"| {name} | {statistics.median(took):.2f} | {max(took):.2f} |")
    print("\n| Screen check | typical s | worst s | things listed |\n|---|---|---|---|")
    for name, typical, worst, found in checks:
        print(f"| {name} | {typical:.2f} | {worst:.2f} | {found} |")
    failures = judge(times, problems)
    print("\n".join(["TIMING FAILED:"] + failures) if failures else f"TIMING PASSED: every step under {LIMIT} s typical.")
    return 1 if failures else 0


def notepad_step(pc, i) -> str:
    said = pc.pc_type_window("Notepad", f"{LONG} number {i}. ")
    return "VERIFIED. " + said if said.status == "ok" else str(said)


def read_clipboard() -> str:
    from .. import paste
    return next((data.decode("utf-16-le", "replace").split("\0", 1)[0] for fmt, data in (paste.save() or []) if fmt == paste.CF_UNICODETEXT), "")
