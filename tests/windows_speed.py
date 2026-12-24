"""Real Windows timings: the old way (read the whole desktop around every step) against the quick way, on Notepad.
Run on the GitHub Windows machine (or your PC, hands off for a minute):  venv\\Scripts\\python tests\\windows_speed.py"""
import os
import statistics
import subprocess
import sys
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
from jarvis import config, confirm, fastpc, pcmcp, winfocus  # noqa: E402
from jarvis.tools import pc, search  # noqa: E402

RUNS = 5


def timed(fn):
    began = time.perf_counter()
    result = fn()
    return time.perf_counter() - began, str(result)


def row(name, before, after):
    cells = [f"{statistics.median(t):.2f} / {max(t):.2f}" for t in (before, after)]
    print(f"| {name} | {cells[0]} | {cells[1]} |", flush=True)


def one_source(query):
    try:
        return list(search.DDGS().text(query, max_results=5))
    except Exception as err:  # the free site sometimes answers nothing: that is timed too, not a crash
        return f"search failed: {err}"


def file_menu():
    pc.pc_look()
    found = [e for e in pc._elements if e[3].strip().lower() == "file" and "notepad" in e[5].lower()]
    return (found[0][0], found[0][1]) if found else None


def measure(fast, spot, used):
    config.PC_FAST = fast
    clicks, keys, waits = [], [], []
    for _ in range(RUNS):
        pc.pc_look()
        took, said = timed(lambda: pc.pc_click(*spot))
        clicks.append(took)
        used["click"] += "Screen now" not in said and "VERIFIED" in said
        took, said = timed(lambda: pc.pc_press("esc"))
        keys.append(took)
        used["key"] += "Screen now" not in said and "VERIFIED" in said
        waits.append(timed(lambda: pc._do_wait_for(window="Notepad", seconds=5))[0])
    return clicks, keys, waits


def main():
    confirm.set_confirmer(lambda question: True)
    confirm.begin_turn("click the file menu and press escape")
    notepad = subprocess.Popen(["notepad.exe"])
    try:
        time.sleep(3)
        winfocus.focus(lambda t: "notepad" in (t or "").lower(), wait=1.0)
        spot = file_menu()
        if spot is None:
            print("No File menu found in Notepad: nothing to measure.")
            return 0
        used = {"click": 0, "key": 0}
        slow = measure(False, spot, used)
        used = {"click": 0, "key": 0}
        fast = measure(True, spot, used)
        print("point check says 'File':", fastpc.still_there("File", *spot), fastpc.names_at(*spot))
        print(f"quick path used: click {used['click']}/{RUNS}, key {used['key']}/{RUNS}")
        print("| Step (seconds: typical / worst) | Before | After |\n|---|---|---|")
        for name, before, after in zip(("Click", "Key press", "Wait for a window"), slow, fast):
            row(name, before, after)
        old, new = [], []
        for query in ("Sebokeng", "speed of light", "who wrote Macbeth"):
            old.append(timed(lambda: one_source(query))[0])
            new.append(timed(lambda: search.web_search(query))[0])
        row("Web search", old, new)
    finally:
        notepad.kill()
        pcmcp.client().close() if hasattr(pcmcp.client(), "close") else None
    return 0


if __name__ == "__main__":
    sys.exit(main())
