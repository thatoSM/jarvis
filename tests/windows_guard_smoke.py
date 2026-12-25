"""On a real Windows: Jarvis sees selected text in Notepad, and a .env window behind another window."""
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


def main():
    folder = Path(tempfile.mkdtemp())
    opened = []
    try:
        opened.append(notepad(folder, ".env", "KEY=not-a-real-key"))
        opened.append(notepad(folder, "report.txt", "my whole report"))
        front = sight.foreground_title()
        picked = fastpc.selected()
        assert picked == "", f"nothing is selected yet, got {picked!r}"
        winsearch.chord("ctrl+a")
        time.sleep(1)
        picked = fastpc.selected()
        assert picked and "my whole report" in picked, f"the selection was not seen: {picked!r}"
        question = fileguard.replace_question(front, "write hello", fastpc.selected)
        assert question and "report.txt" in question, question
        print("selection: OK -", question)
        found = fileguard.visible_secret()
        print("on screen:", winfocus.on_screen())
        assert found and ".env" in found, f"the .env window behind was not caught: {found!r}"
        print("secret behind: OK -", found)
    finally:
        for process in opened:
            process.kill()


if __name__ == "__main__":
    main()
