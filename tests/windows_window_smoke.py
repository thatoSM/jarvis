"""On a real Windows: the window that gets read is the one in front, even when its title starts with "Jarvis"."""
import ctypes
import io
import os
import subprocess
import sys
import tempfile
import time
from ctypes import wintypes
from pathlib import Path

from PIL import Image

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis import screenread, winfocus  # noqa: E402
from jarvis.realtest import run  # noqa: E402

TITLE = "Jarvis build brief jarvis-test"


def main():
    folder = Path(tempfile.mkdtemp())
    page = folder / "brief.html"
    page.write_text(f"<!doctype html><title>{TITLE}</title><body style='background:#fff;font-size:28px'><p>Left edge of the page.</p>", encoding="utf-8")
    small = subprocess.Popen([sys.executable, "-c", "import tkinter as tk; r = tk.Tk(); r.title('small window behind'); "
                              "r.geometry('420x300+600+300'); r.mainloop()"])
    world = run.World()
    try:
        time.sleep(3)
        exe = world._browser_exe()
        browser = subprocess.Popen([exe, f"--user-data-dir={folder / 'profile'}", "--no-first-run", "--no-default-browser-check",
                                    "--disable-sync", "--new-window", "--start-maximized", page.as_uri()])
        world.browsers.append(browser)
        end = time.monotonic() + 60
        while not winfocus.focus(lambda t: TITLE in t, wait=1.0):
            assert time.monotonic() < end, "the browser window did not come to the front"
            time.sleep(1)
        time.sleep(3)
        user32 = ctypes.windll.user32
        front = winfocus.front()
        picked = screenread._usable_window(user32)
        assert picked == front, f"picked {picked}, the front window is {front}"
        program = winfocus.front_program()  # game mode ends when this program's window is gone
        assert program and program[1].endswith(".exe") and winfocus.has_window(*program), program
        assert not winfocus.has_window(program[0], "another.exe")
        full = screenread._grab_local()
        jpeg, size, cropped = screenread.prepare(full)
        rect = wintypes.RECT()
        user32.GetWindowRect(front, ctypes.byref(rect))
        screen = (user32.GetSystemMetrics(0), user32.GetSystemMetrics(1))
        want = screenread.scale_box((rect.left, rect.top, rect.right, rect.bottom), screen, Image.open(io.BytesIO(full)).size)
        print("screen", screen, "window", want, "picture", size)
        (Path(os.environ.get("RUNNER_TEMP", ".")) / "testpage-window.jpg").write_bytes(jpeg)
        assert cropped and screenread.last_hwnd == front, "the picture was not cropped to the front window"
        assert size == (want[2] - want[0], want[3] - want[1]), f"the full page is not in the picture: {size} vs {want}"
        print("window: OK")
    finally:
        world.close()
        small.kill()


if __name__ == "__main__":
    main()
