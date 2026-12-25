"""On a real Windows: Jarvis sees selected text in Notepad, and a .env window behind another window."""
import ctypes
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis import fastpc, fileguard, sight, winfocus, winsearch  # noqa: E402


def notepad(folder, name, text):
    path = folder / name
    path.write_text(text, encoding="utf-8")
    process = subprocess.Popen(["notepad.exe", str(path)])
    end = time.monotonic() + 60
    while not winfocus.focus(lambda t: name in t, wait=1.0):
        assert time.monotonic() < end, f"Notepad with {name} did not come to the front: {[t for _h, t in winfocus.windows()]}"
        time.sleep(1)
    time.sleep(1)
    return process


def place(name, left, top, width, height):
    hwnd = next(h for h, t in winfocus.windows() if name in t)
    ctypes.windll.user32.ShowWindow(hwnd, 9)
    ctypes.windll.user32.MoveWindow(hwnd, left, top, width, height, True)
    time.sleep(1)


def main():
    folder = Path(tempfile.mkdtemp())
    opened = []
    try:
        opened.append(notepad(folder, ".env", "KEY=not-a-real-key"))
        opened.append(notepad(folder, "report.txt", "my whole report"))
        # the .env window sticks out well to the left of and above the report
        place(".env", 0, 0, 600, 500)
        place("report.txt", 250, 150, 600, 500)
        front = sight.foreground_title()
        print("cursor is in:", fastpc.field())
        picked = fastpc.selected()
        assert picked == "", f"nothing is selected yet, got {picked!r}"
        winsearch.chord("ctrl+a")
        time.sleep(1)
        picked = fastpc.selected()
        assert picked, f"the selection was not seen: {picked!r}"
        question = fileguard.replace_question(front, "write hello", fastpc.selected)
        assert question and "report.txt" in question, question
        print("selection: OK -", question)
        found = fileguard.visible_secret()
        print("on screen:", winfocus.on_screen())
        assert found and ".env" in found, f"the .env window behind was not caught: {found!r}"
        print("secret behind: OK -", found)
        place(".env", 300, 200, 300, 200)  # now wholly under the report
        assert fileguard.visible_secret() is None, f"a covered window counted as seen: {winfocus.on_screen()}"
        print("secret covered: OK")
    finally:
        for process in opened:
            process.kill()


if __name__ == "__main__":
    main()
