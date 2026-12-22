"""On a real Windows machine: can the practice window come to the front, and does offline reading see its number?
Prints what happened. It never fails the build: a shared CI desktop can keep another window in front."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis import daily30, offlinescreen, sight  # noqa: E402

desktop = daily30.Desktop()
text, expected = daily30.screen_page("what does this error say")
try:
    print("window in front:", desktop.show(text), "| title:", sight.foreground_title())
    for name, reply in (("offline read", offlinescreen.read()), ("OCR only", offlinescreen.read(ui=lambda: ""))):
        print(f"{name}: number {expected} {'FOUND' if expected in (reply or '') else 'NOT found'} in: {str(reply)[:300]}")
finally:
    desktop.hide()
