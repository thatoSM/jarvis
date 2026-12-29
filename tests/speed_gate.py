"""Are the steps you use most as fast as before? Same Windows machine, old code against new, cold and warm.

    python tests/speed_gate.py OLD_FOLDER NEW_FOLDER      compares; exit 1 when a step got slower
    python tests/speed_gate.py --measure FOLDER           one fresh Jarvis: prints the times as JSON

"cold" is the first time in a fresh Jarvis, "warm" the middle of the later ones. The two versions take turns, so a busy
moment on the machine hits both."""
import json
import statistics
import subprocess
import sys
import time

ROUNDS, REPEATS = 3, 4
ALLOWED_RATIO, ALLOWED_SECONDS = 1.2, 0.3  # timing on a shared machine swings this much with no change at all


def measure(folder: str) -> dict:
    sys.path.insert(0, folder)
    from jarvis import config, confirm, fastpc, winfocus
    from jarvis.tools import apps, pc
    config.OVERLAY, config.PC_CONTROL = False, True
    confirm.set_confirmer(lambda question: True)
    getattr(fastpc, "warm_up", lambda: None)()  # whatever that version did when it started
    time.sleep(5)  # the first words come later than this
    times, failed = {}, []

    def step(name, run):
        confirm.begin_turn(name)
        began = time.perf_counter()
        said = str(run())
        times.setdefault(name, []).append(time.perf_counter() - began)
        if said.startswith(("I did not", "FAILED", "NOT DONE", "Nothing")):
            failed.append(f"{name}: {said[:120]}")
        time.sleep(0.5)

    def click():
        import ctypes
        from ctypes import wintypes
        rect = wintypes.RECT()
        ctypes.windll.user32.GetWindowRect(winfocus.front(), ctypes.byref(rect))
        pc.pc_look()
        return pc.pc_click((rect.left + rect.right) // 2, (rect.top + rect.bottom) // 2)

    subprocess.run(["taskkill", "/f", "/im", "notepad.exe"], capture_output=True)
    for _ in range(REPEATS):
        step("open", lambda: apps.open_app("notepad"))
        time.sleep(1.0)
        step("new tab", lambda: pc.pc_press("ctrl+n"))
        step("type", lambda: pc.pc_type_window("Notepad", "maize"))
        step("press", lambda: pc.pc_press("ctrl+a"))
        pc.pc_press("delete")  # an empty page: closing it has nothing to ask about
        step("click", click)
        if not failed:  # untimed: what Windows lets us read just before closing, so a refusal to close can be explained
            from jarvis import uia
            front = winfocus.front()
            print("before close:", repr(winfocus.title(front) if hasattr(winfocus, "title") else ""), uia.tabs(front),
                  str(uia.text_area(front))[:80], "window text:", str(getattr(uia, "read_text", lambda _: "old version")(front))[:80], flush=True)
        step("close", lambda: pc.pc_press("alt+f4"))
        subprocess.run(["taskkill", "/f", "/im", "notepad.exe"], capture_output=True)
        time.sleep(1.0)
    return {"times": times, "failed": failed}


def judge(old: list, new: list) -> list:
    """Rows of (step, cold/warm, old seconds, new seconds, too slow)."""
    rows = []
    for name in old[0]["times"]:
        for kind, pick in (("cold", lambda t: t[:1]), ("warm", lambda t: t[1:])):
            a, b = (statistics.median(x for run in side for x in pick(run["times"].get(name, [float("inf")] * 2))) for side in (old, new))
            rows.append((name, kind, a, b, b > a * ALLOWED_RATIO + ALLOWED_SECONDS))
    return rows


def main(old: str, new: str) -> int:
    runs = {old: [], new: []}
    for _ in range(ROUNDS):
        for folder in (old, new):
            done = subprocess.run([sys.executable, __file__, "--measure", folder], capture_output=True, text=True, timeout=600)
            print(done.stdout[-3000:], done.stderr[-3000:])
            runs[folder].append(json.loads(done.stdout.strip().splitlines()[-1]))
    rows = judge(runs[old], runs[new])
    for name, kind, a, b, slow in rows:
        print(f"{'SLOWER' if slow else 'ok':6}  {name:8} {kind}: before {a:.2f} s, now {b:.2f} s")
    broke = {f for run in runs[new] for f in run["failed"]} - {f for run in runs[old] for f in run["failed"]}
    for line in sorted(broke):
        print(f"FAILED now, worked before: {line}")
    return 1 if broke or any(row[4] for row in rows) else 0


if __name__ == "__main__":
    if sys.argv[1] == "--measure":
        print(json.dumps(measure(sys.argv[2])))
    else:
        sys.exit(main(sys.argv[1], sys.argv[2]))
