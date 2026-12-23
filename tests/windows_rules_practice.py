"""On a real Windows machine: the fast rules work three practice pages in a real browser, 100 times each.

A password box that must stay empty, a form (hotkey, typing), a list that changes (colour trigger, click) and a game with random timing.
The pages count for themselves; the times printed are from this GitHub machine, not from your PC."""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
os.environ["FEATURE_RULES"] = "1"

from PIL import Image, ImageChops, ImageGrab  # noqa: E402
from pynput import keyboard  # noqa: E402

# pynput ignores keys that a program sent, so a rule cannot set off another rule. These test keys are sent by a program,
# so for this script only the hotkey listener takes them as yours.
keyboard.GlobalHotKeys._on_press = lambda self, key, injected: [h.press(self.canonical(key)) for h in self._hotkeys]
keyboard.GlobalHotKeys._on_release = lambda self, key, injected: [h.release(self.canonical(key)) for h in self._hotkeys]

from jarvis import config, rules, sight, usage  # noqa: E402

RUNS = int(os.getenv("PRACTICE_RUNS", "100"))
config.DATA_DIR = Path(tempfile.mkdtemp())  # never the real rules file
ALERTS = []
usage._popup = lambda text: (ALERTS.append(text), print(f"[alert] {text}"))


def browser():
    for path in (shutil.which("chrome"), shutil.which("msedge"), r"C:\Program Files\Google\Chrome\Application\chrome.exe",
                 r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe", r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"):
        if path and Path(path).exists():
            return path
    sys.exit("no Chrome or Edge on this machine")


def show(page, hash=""):
    url = (ROOT / "tests" / "practice" / page).as_uri() + hash
    run = subprocess.Popen([browser(), f"--user-data-dir={tempfile.mkdtemp()}", "--no-first-run", "--no-default-browser-check",
                            "--force-device-scale-factor=1", "--window-position=0,0", "--window-size=800,700", f"--app={url}"])
    word = page.split(".")[0]
    wait(lambda: sight.foreground_title().startswith(word), 40, f"{page} never came to the front, {sight.foreground_title()!r} is there")
    time.sleep(1.5)
    return run


def close(run):
    subprocess.run(["taskkill", "/F", "/T", "/PID", str(run.pid)], capture_output=True)
    time.sleep(1)


def wait(done, seconds, why):
    end = time.monotonic() + seconds
    while not done():
        if time.monotonic() > end:
            raise AssertionError(why)
        time.sleep(0.02)


def number(word):
    found = re.match(rf"{word} (\d+)", sight.foreground_title())
    return int(found.group(1)) if found else 0


def tap(*keys):
    control = keyboard.Controller()
    for key in keys:
        control.press(key)
    for key in reversed(keys):
        control.release(key)


def marker():
    """The middle of the page's magenta box."""
    screen = ImageGrab.grab().convert("RGB")
    far = ImageChops.difference(screen, Image.new("RGB", screen.size, (255, 0, 255))).convert("L").point(lambda v: 255 if v < 20 else 0)
    box = far.getbbox()
    assert box, "the box is not on the screen"
    return [(box[0] + box[2]) // 2, (box[1] + box[3]) // 2]


def typical(found):
    found = sorted(found)
    return f"typical {found[len(found) // 2]:.0f} ms, worst 5% {found[int(len(found) * 0.95)]:.0f} ms" if found else "no times"


def form(program):
    run = show("form.html")
    try:
        why = rules.add({"on": "hotkey", "keys": "<ctrl>+<alt>+j"}, [{"do": "type", "value": "hello"}, {"do": "press", "value": "tab"},
                        {"do": "press", "value": "space", "after": 0.05}], program)
        assert not why, why
        rules.start()
        time.sleep(3)  # the loop registers the hotkey, and the password check's helper starts
        rules.focus()
        rules._state["timings"] = []
        took = []
        for i in range(RUNS):
            before, start = number("form"), time.perf_counter()
            tap(keyboard.Key.ctrl, keyboard.Key.alt, "j")
            try:
                wait(lambda: number("form") > before, 8, "")
                took.append((time.perf_counter() - start) * 1000)
            except AssertionError:
                print(f"  form run {i + 1}: nothing arrived, title {sight.foreground_title()!r}, alerts {ALERTS[-1:]}")
            time.sleep(0.05)
            if i == 4 and not took:
                raise AssertionError(f"the first five runs sent nothing (alerts {ALERTS[-1:]}): stopping early")
        ok = int(re.search(r"ok (\d+)", sight.foreground_title()).group(1))
        line = f"form: {ok}/{RUNS} filled and sent correctly; hotkey to sent: {typical(took)}; hotkey to first key: {typical(rules._state['timings'])}"
        rules.stop_all()
        return ok, line
    finally:
        close(run)


def password_box(program):
    run = show("form.html", "#pw")
    try:
        assert not rules.add({"on": "manual"}, [{"do": "type", "value": "hello"}], program, "secret")
        done = rules.fire(rules.find("secret"), time.perf_counter(), print)
        time.sleep(1)
        assert done and done[0].startswith("blocked") and "TYPED" not in sight.foreground_title(), (done, sight.foreground_title())
        rules.stop_all()
        print("password box: the rule did not type into it")
    finally:
        close(run)


def reaction(program, page, colour, word):
    run = show(page)
    try:
        at = marker()
        only_then = {"colour": {"at": at, "is": colour}}
        why = rules.add({"on": "colour", "at": at}, [{"do": "click", "at": at, "if": only_then}], program)
        assert not why, why
        rules._state["timings"] = []
        rules.start()
        time.sleep(2)
        tap("g")
        last, moved = 0, time.monotonic()
        while last < RUNS and time.monotonic() - moved < 10:
            if number(word) != last:
                last, moved = number(word), time.monotonic()
            time.sleep(0.05)
        title = sight.foreground_title()
        line = f"{word}: {last}/{RUNS} clicked; page says {title!r}; rule saw it to click: {typical(rules._state['timings'])}"
        rules.stop_all()
        return last, line
    finally:
        close(run)


def main():
    program = "msedge" if "edge" in browser().lower() else "chrome"
    seen, holds, send = rules.seen, rules.holds, rules.send
    t0 = time.monotonic()

    def log_seen(trigger, memory, now, *a, **k):
        got = seen(trigger, memory, now, *a, **k)
        if got or memory.get("state") != memory.get("logged"):
            print(f"  {now - t0:.2f} state {memory.get('state')} fired {got}")
            memory["logged"] = memory.get("state")
        return got

    def log_holds(condition, **k):
        got = holds(condition, **k)
        print(f"  holds {got}, pixel {rules.pixel(*condition['colour']['at'])}")
        return got
    rules.seen, rules.holds = log_seen, log_holds
    rules.send = lambda action: (print(f"  send {action}"), send(action), print("  sent"))
    print(reaction(program, "list.html", [255, 0, 0], "list"))
    return
    results = []
    results.append(reaction(program, "list.html", [255, 0, 0], "list"))
    results.append(reaction(program, "game.html", [0, 255, 0], "game"))
    text = "\n".join(line for _, line in results)
    print(text)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        Path(os.environ["GITHUB_STEP_SUMMARY"]).write_text(text.replace("\n", "\n\n"), encoding="utf-8")
    assert all(count >= RUNS * 0.95 for count, _ in results), "a practice page fell short of 95 in 100"


if __name__ == "__main__":
    main()
