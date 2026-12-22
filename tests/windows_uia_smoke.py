"""On a real Windows: jarvis/uia.py reads a real browser's tabs, selects one, and reads the box with the cursor."""
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis import sight, uia, winfocus  # noqa: E402
from jarvis.tools import pc, tabs  # noqa: E402


def browser():
    for base in (os.environ.get("PROGRAMFILES(X86)", ""), os.environ.get("PROGRAMFILES", "")):
        for tail in (r"Microsoft\Edge\Application\msedge.exe", r"Google\Chrome\Application\chrome.exe"):
            if base and os.path.exists(os.path.join(base, tail)):
                return os.path.join(base, tail)
    raise SystemExit("no Edge or Chrome on this machine")


def main():
    folder = Path(tempfile.mkdtemp())
    files = []
    for name in ("Inbox", "GitHub", "Google"):
        page = folder / f"{name}.html"
        page.write_text(f"<!doctype html><title>{name} jarvis-test</title><h1>{name}</h1><div role='tab'>Web tab</div>", encoding="utf-8")
        files.append(page.as_uri())
    process = subprocess.Popen([browser(), f"--user-data-dir={folder / 'profile'}", "--no-first-run", "--no-default-browser-check",
                                "--new-window", *files])
    try:
        names, end = [], time.monotonic() + 60
        while time.monotonic() < end and len(names) < 3:
            time.sleep(3)
            winfocus.focus(lambda t: "jarvis-test" in t)
            names = uia.tabs(winfocus.front()) or []
        print("tabs:", names)
        clean = [tabs._name(n) for n in names]
        assert sorted(clean) == ["GitHub jarvis-test", "Google jarvis-test", "Inbox jarvis-test"], clean
        index = clean.index("Google jarvis-test")
        assert uia.select_tab(winfocus.front(), index), "select failed"
        time.sleep(1)
        print("front:", ascii(sight.foreground_title()))  # WHY ascii: Edge puts a zero-width space in its title
        assert pc.page_title(sight.foreground_title()).startswith("Google jarvis-test"), ascii(sight.foreground_title())
        box = uia.focused()
        print("focused:", {k: box[k] for k in ("password", "name")} if box else box)
        assert box is not None and box["password"] is False
        print("uia: OK")
    finally:
        subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"], capture_output=True)


if __name__ == "__main__":
    main()
