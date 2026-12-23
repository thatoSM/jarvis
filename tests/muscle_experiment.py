"""MUSCLE MEMORY experiment on a real Windows desktop: 20 everyday jobs, 10 runs, four ways. Raw rows go to a CSV.

  normal         the job done step by step reading the whole screen around each step (NO Google call is made: your real
                 "slow way" also waits for Google once or more per step, so it is slower than this column)
  replay         the learned job, after you stop talking
  replay+early   the learned job started at your third word
  early changed  started early, then you end the sentence differently: undo, then the job you really said

"worked" means the right words are in Notepad afterwards, not only that the tools said so.

"Seconds" = from the moment you stop talking until the job is finished (0.35 s of talking per word is assumed).
Run:  venv\\Scripts\\python tests\\muscle_experiment.py [runs] [jobs] [first job]      (hands off the mouse and keyboard)"""
import concurrent.futures
import csv
import os
import statistics
import subprocess
import sys
import tempfile
import time

os.environ.setdefault("JARVIS_DATA_DIR", tempfile.mkdtemp(prefix="muscle-"))  # never your own data
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import config, confirm, muscle, uia, winfocus  # noqa: E402

WORD_SECONDS = 0.35
OUT = os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "docs", "muscle-raw.csv")


def step(tool, **args):
    return {"tool": tool, "args": args}


def write(text):
    return step("pc_type_window", window="Notepad", text=text)


TEXTS = ["milk and bread", "ring mum", "study at six", "physics test friday", "drink water", "feed the dog", "rent is due monday",
         "chapter two tonight", "charge the phone", "water the plants", "form is ready", "tidy the desk", "bed by ten", "chess practice",
         "bring the charger", "gym at five", "notes for class", "files are saved", "fix the bike", "plan the week"]
# 20 everyday jobs: wait for Notepad and write a line. No new-tab step: the GitHub machine has the old Notepad without tabs,
# where ctrl+w closes the whole app (the first run of this experiment found that).
JOBS = {f"make a note saying {t}": [step("pc_wait_for", window="Notepad"), write(t)] for t in TEXTS}


def classic_notepad_text_area(handle):
    """The GitHub machine has the old Notepad, whose text box our UI Automation check sees only as a plain pane (found by the
    first run). Here, and only here, it is read with the plain Windows message instead. Your PC's Notepad does not need this."""
    import ctypes
    user32 = ctypes.windll.user32
    edit = user32.FindWindowExW(handle, None, "Edit", None)
    if not edit:
        return real_text_area(handle)
    text = ctypes.create_unicode_buffer(20000)
    user32.SendMessageW(edit, 0x000D, 20000, text)  # WM_GETTEXT
    return {"name": "Text editor", "text": text.value}


real_text_area = uia.text_area


def windows():
    return sorted(t.lstrip("*") for _h, t in winfocus.windows())


def state():
    """What an undo must give back: the same windows, and the same text in Notepad."""
    front = uia.text_area(winfocus.front()) or {}
    return windows(), (front.get("text") or "").strip()


def reset_notepad(running):
    if running:
        running.kill()
    subprocess.run(["taskkill", "/f", "/im", "notepad.exe"], capture_output=True)
    subprocess.run(["powershell", "-NoProfile", "-Command",
                    "Remove-Item \"$env:LOCALAPPDATA\\Packages\\Microsoft.WindowsNotepad_*\\LocalState\\TabState\" -Recurse -Force -ErrorAction SilentlyContinue"],
                   capture_output=True)
    process = subprocess.Popen(["notepad.exe"])
    time.sleep(2.5)
    winfocus.focus(lambda t: "notepad" in (t or "").lower(), wait=0.5)
    return process


def text_of(template):
    return template.split("saying ", 1)[1]


def done(result, template):
    """Really done: the tools said so AND the words are in Notepad."""
    return result is not None and str(result) == "Done." and state()[1] == text_of(template)


def run_one(template, way, tools, other):
    """(seconds after you stop talking, worked, undo clean or None, wrong start)."""
    confirm.begin_turn(template)
    talk = WORD_SECONDS * len(template.split())
    began = time.monotonic()
    if way in ("normal", "replay"):
        config.PC_FAST = way == "replay"
        time.sleep(talk)
        stopped = time.monotonic()
        result = muscle.replay(template, tools=tools)
        took = time.monotonic() - stopped
        return took, done(result, template), None, False
    config.PC_FAST = True
    words = template.split()
    before = state()
    pool = concurrent.futures.ThreadPoolExecutor(max_workers=1)
    running, started = None, None
    for i in range(len(words)):
        time.sleep(WORD_SECONDS)
        said = " ".join(words[: i + 1])
        if way == "early changed" and i == len(words) - 1:
            break  # the last word turns out different
        if running is None and (started := muscle.early(said)):
            running = pool.submit(muscle.replay, started, "", tools)
    stopped = time.monotonic()
    if way == "replay+early":
        result = muscle.settle(template, running, template, lambda w: None) if running else muscle.replay(template, tools=tools)
        pool.shutdown()
        took = time.monotonic() - stopped
        return took, done(result, template), None, bool(running and started != template)
    clean = None
    if running:
        first = running.result()
        undone = muscle.undo(started, tools)
        after = state()
        clean = str(first) == "Done." and undone and after == before  # a job that typed nothing proves no undo
        if not clean:
            print(f"not clean: {str(first)!r} {before!r} -> {after!r}")
    pool.shutdown()
    result = muscle.replay(other, tools=tools)  # what you really said
    took = time.monotonic() - stopped
    return took, done(result, other), clean, bool(running)


def main(argv):
    runs = int(argv[1]) if len(argv) > 1 else 10
    first = int(argv[3]) if len(argv) > 3 else 0
    count = int(argv[2]) if len(argv) > 2 else len(JOBS)
    jobs = dict(list(JOBS.items())[first: first + count])
    uia.text_area = classic_notepad_text_area
    confirm.set_confirmer(lambda question: True)
    muscle.save({t: {"steps": s, "state": "trusted", "undo_tested": True, "early_off": False} for t, s in jobs.items()})
    tools = muscle._tools()
    os.makedirs(os.path.dirname(OUT), exist_ok=True)
    rows, notepad = [], None
    with open(OUT, "w", newline="", encoding="utf-8") as f:
        out = csv.writer(f)
        out.writerow(["job", "way", "run", "seconds_after_you_stop", "worked", "undo_clean", "started_early"])
        for index, template in enumerate(jobs):
            other = list(jobs)[(index + 1) % len(jobs)]
            for way in ("normal", "replay", "replay+early", "early changed"):
                for run in range(1, runs + 1):
                    notepad = reset_notepad(notepad)  # every run starts from the same empty Notepad
                    book = muscle.load()
                    for name in (template, other):
                        book[name].update(state="trusted", undo_tested=True, early_off=False)  # each run is measured on its own
                    muscle.save(book)
                    try:
                        took, worked, clean, early = run_one(template, way, tools, other)
                    except Exception as err:
                        print(f"{template} / {way} / {run}: {type(err).__name__}: {err}")
                        took, worked, clean, early = 0.0, False, None, False
                    row = [template, way, run, f"{took:.2f}", int(worked), "" if clean is None else int(clean), int(early)]
                    out.writerow(row)
                    f.flush()
                    rows.append(row)
    reset_notepad(notepad).kill()
    print("| Way | runs | typical s | worst s | worked | started early | undos clean |\n|---|---|---|---|---|---|---|")
    for way in ("normal", "replay", "replay+early", "early changed"):
        mine = [r for r in rows if r[1] == way]
        times = [float(r[3]) for r in mine if r[4]]
        undos = [r[5] for r in mine if r[5] != ""]
        print(f"| {way} | {len(mine)} | {statistics.median(times) if times else 0:.2f} | {max(times) if times else 0:.2f} | "
              f"{sum(r[4] for r in mine)}/{len(mine)} | {sum(r[6] for r in mine)} | {f'{sum(undos)}/{len(undos)}' if undos else '-'} |")
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
