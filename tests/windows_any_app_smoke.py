"""On a real Windows machine: the parts of "control any app, honestly" that a pretend PC cannot prove.
   python tests\\windows_any_app_smoke.py          the checks and the old-against-new times
   python tests\\windows_any_app_smoke.py fans     a real FanControl switches its configuration

"By eye" uses a drawn window that lists nothing for Windows. The only pretend part is Gemini's answer (CI has no key): the test
gives it the true place of the drawn button. So it proves the picture, the place on the screen and the click, not Gemini's eyesight."""
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
os.environ.setdefault("PC_CONTROL", "1")
from jarvis import confirm, fans, fastpc, pcmcp, screenread, sight, usage, winfocus, winsearch  # noqa: E402
from jarvis.pcbench import env  # noqa: E402
from jarvis.tools import apps, pc  # noqa: E402

RUNS = 5
failures, asked, answer = [], [], {"yes": True}


def check(what, good, seen=""):
    print(("OK    " if good else "FAIL  ") + what + (f"   [{str(seen).splitlines()[0][:230] if str(seen) else ''}]"), flush=True)
    if not good:
        failures.append(what)


def ask(words="do the job", yes=True):
    confirm.end_turn()
    confirm.begin_turn(words)
    asked.clear()
    answer["yes"] = yes


def canvas_app():
    """A window with two drawn buttons and nothing Windows can list. Runs in its own process."""
    import ctypes
    import tkinter as tk
    ctypes.windll.shcore.SetProcessDpiAwareness(2)
    out, root = Path(sys.argv[2]), tk.Tk()
    root.title("Canvas Studio")
    root.geometry("700x400+60+60")
    canvas = tk.Canvas(root, width=700, height=400, bg="white")
    canvas.pack()
    spots = {"Launch": (150, 200), "Arrow": (500, 200)}
    for name, (x, y) in spots.items():
        canvas.create_rectangle(x - 70, y - 30, x + 70, y + 30, fill="#dde")
        canvas.create_text(x, y, text=name)

    def clicked(event):
        for name, (x, y) in spots.items():
            if abs(event.x - x) <= 70 and abs(event.y - y) <= 30:
                with open(out / "clicks.txt", "a") as f:
                    f.write(name + "\n")
    canvas.bind("<Button-1>", clicked)
    root.update()
    (out / "places.json").write_text(json.dumps({n: (canvas.winfo_rootx() + x, canvas.winfo_rooty() + y) for n, (x, y) in spots.items()}))
    root.mainloop()


def by_eye():
    folder = Path(tempfile.mkdtemp())
    app = subprocess.Popen([sys.executable, __file__, "canvas", str(folder)])
    try:
        end = time.monotonic() + 30
        while not (folder / "places.json").exists() and time.monotonic() < end:
            time.sleep(0.2)
        places = json.loads((folder / "places.json").read_text())
        check("the drawn window comes to the front", winfocus.focus(lambda t: t == "Canvas Studio", wait=1.0), sight.foreground_title())
        listed = fastpc.read_window() or ""
        check("Windows lists no drawn button", "Launch" not in listed, listed or "nothing listed")

        def gemini(name, does):
            def model(images, prompt):
                left, top, right, bottom = fastpc.front_box()
                (x, y), wide, high = places[name], right - left, bottom - top
                box = [(y - 30 - top) / high, (x - 70 - left) / wide, (y + 30 - top) / high, (x + 70 - left) / wide]
                return json.dumps({"found": True, "box_2d": [round(1000 * n) for n in box], "label": name, "does": does, "password": False})
            return model
        clicks = lambda: (folder / "clicks.txt").read_text().split() if (folder / "clicks.txt").exists() else []  # noqa: E731
        ask()
        screenread._model_call = gemini("Launch", "start")
        began = time.perf_counter()
        said = pc.aimed(pc.pc_use)("Launch", target="Canvas Studio")
        took = time.perf_counter() - began
        time.sleep(0.5)
        check(f"a drawn button is found and clicked ({took:.2f} s without Gemini's own time)", clicks() == ["Launch"], said)
        screenread._model_call = gemini("Arrow", "send")
        ask(yes=False)
        said = pc.aimed(pc.pc_steps)(["click Arrow"], target="Canvas Studio")
        time.sleep(0.5)
        check("a drawn send button asks, and no means not clicked", len(asked) == 1 and clicks() == ["Launch"], said)
    finally:
        app.kill()


def honest_keys():
    path = Path(tempfile.mkdtemp()) / "story.txt"
    path.write_text("one line", encoding="utf-8")
    app = subprocess.Popen(["notepad.exe", str(path)])
    try:
        ask("add to story.txt")
        said = pc.pc_wait_for(window="story.txt", seconds=20)
        press = pc.aimed(pc.pc_press)
        said = press("ctrl+c", target="Notepad")
        check("copy with nothing selected is not called done", said.status == "unconfirmed", said)
        press("ctrl+a", target="Notepad")
        said = press("ctrl+c", target="Notepad")
        check("copy is proved by the clipboard", said.status == "ok", said)
        press("end", target="Notepad")
        said = pc.pc_type_window("Notepad", " and more")
        check("typed", said.status == "ok", said)
        said = press("ctrl+s", target="Notepad")
        check("save is proved by the title", said.status == "ok" and "more" in path.read_text(encoding="utf-8"), said)
    finally:
        app.kill()


def password_box():
    with env.test_page() as url:
        ask("open the page")
        said = apps.open_website(url)
        check("a page counts as open when the browser shows it", said.status == "ok", said)
        print("waiting for the page:", pc.pc_wait_for(window=env.PAGE_TITLE, seconds=30)[:300], "| windows:", [t for _h, t in winfocus.windows()], flush=True)
        for _ in range(8):
            pc.pc_look(True)
            if box := next((e for e in pc._elements if e[2] == "edit" and "password" in e[3].lower()), None):
                break
            time.sleep(1)
        winsearch_type, typed = winsearch.type_text, []
        winsearch.type_text = lambda text: typed.append(text)
        try:
            pc.pc_click(box[0], box[1])
            check("the cursor is in the password box", bool((fastpc.field() or {}).get("password")), fastpc.field())
            for keys in ("h", "ctrl+v"):
                said = pc.pc_press(keys)
                check(f"a password cannot go in with {keys}", said.reason == "password", said)
        finally:
            winsearch.type_text = winsearch_type
        pcmcp.client().call("Shortcut", {"shortcut": "ctrl+w"})


JOB = ["open notepad", "wait_window Notepad", "window Notepad: sent from one job ", "open character map", "wait_window Character Map", "in Notepad",
       "press ctrl+a", "press ctrl+c"]


def one_by_one():
    """What the model had to do before: one call for each action, each with its own look at the screen."""
    press = pc.aimed(pc.pc_press)
    return [apps.open_app("notepad"), pc.pc_wait_for(window="Notepad"), pc.pc_type_window("Notepad", "sent from one job "), apps.open_app("character map"),
            pc.pc_wait_for(window="Character Map"), press("ctrl+a", target="Notepad"), press("ctrl+c", target="Notepad")]


def times():
    rows = {}
    for name, job in (("one call per step", one_by_one), ("one job", lambda: [pc.aimed(pc.pc_steps)(JOB, target="Notepad")])):
        for _ in range(RUNS):
            session = env.Session()
            subprocess.run(["taskkill", "/IM", "charmap.exe", "/F"], capture_output=True)
            ask()
            began = time.perf_counter()
            said = job()
            rows.setdefault(name, []).append((time.perf_counter() - began, len(said)))
            check(f"{name}: every step worked", all(s.status == "ok" for s in said), next((s for s in said if s.status != "ok"), said[-1]))
            subprocess.run(["taskkill", "/IM", "charmap.exe", "/F"], capture_output=True)
            session.cleanup()
    print("\n| The same job in two apps | calls to the model | typical s | worst s |\n|---|---|---|---|")
    for name, runs in rows.items():
        print(f"| {name} | {runs[0][1]} | {statistics.median(t for t, _ in runs):.2f} | {max(t for t, _ in runs):.2f} |")
    print("(the time Gemini needs for each call comes on top and is not measured here)\n", flush=True)


def speed():
    began = time.perf_counter()
    said = usage.speed_test()
    check(f"the speed test gives a number ({time.perf_counter() - began:.0f} s)", said.status == "ok", said)


def fan_program():
    program = fans.find_program() or next(Path("C:/ProgramData/chocolatey").rglob(fans.PROGRAM), None)
    check("FanControl is found", program is not None, program)
    folder = program.parent / "Configurations"
    subprocess.Popen([str(program), "-m"], cwd=program.parent)
    time.sleep(25)
    subprocess.run([str(program), "-e"], cwd=program.parent, timeout=60)  # it writes its first configuration when it closes
    time.sleep(8)
    print("files:", [str(f.relative_to(program.parent)) for f in program.parent.rglob("*") if f.suffix in (".json", ".txt", ".log") or f.name == "CACHE"][:40])
    subprocess.Popen([str(program), "-m"], cwd=program.parent)
    time.sleep(10)
    print("folder:", [f.name for f in folder.glob("*")] if folder.exists() else "missing", "| found while running:", fans.find_program())
    print("CACHE before:", (folder / "CACHE").read_text(encoding="utf-8", errors="replace") if (folder / "CACHE").exists() else "none")
    first = next(folder.glob("*.json"), None)  # a machine without fans saves none: an empty one is enough to switch to
    for name in ("Quiet test", "Loud test"):
        (folder / f"{name}.json").write_text(first.read_text(encoding="utf-8") if first else "{}", encoding="utf-8")
    time.sleep(10)
    for name in ("Loud test", "Quiet test"):
        said = fans.use(name.split()[0].lower())
        check(f"switching to {name} is asked for, not called done", said.status == "unconfirmed", said)
        time.sleep(8)
    subprocess.run([str(program), "-e"], cwd=program.parent, timeout=60)
    time.sleep(8)
    cache = (folder / "CACHE").read_text(encoding="utf-8", errors="replace") if (folder / "CACHE").exists() else ""
    check("FanControl itself wrote down that it used it", "Quiet test" in cache, cache.replace("\n", " "))


def main():
    pc.config.PC_CONTROL = True
    confirm.set_confirmer(lambda question: asked.append(question) or answer["yes"])
    if sys.argv[1:] == ["fans"]:
        fan_program()
    else:
        pcmcp.client().start()
        fastpc.field()
        for part in (speed, honest_keys, by_eye, password_box, times):
            try:
                part()
            except Exception as err:
                check(f"{part.__name__} ran to the end", False, f"{type(err).__name__}: {err}")
        pcmcp.client().close()
    print("FAILED: " + "; ".join(failures) if failures else "PASSED")
    sys.stdout.flush()
    os._exit(1 if failures else 0)


if __name__ == "__main__":
    canvas_app() if sys.argv[1:2] == ["canvas"] else main()
