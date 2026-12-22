"""The new bar on a real Windows machine: does it open, stay out of focus, and how much processor time does it use?
Fails the build if the bar cannot be drawn or steals the focus; CPU numbers are printed."""
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis import captions, look, sight, winfocus  # noqa: E402

model = captions.CaptionModel()
front = winfocus.front()
bar = look.open_bar(model)
assert bar is not None, "the new bar did not start"


def cpu(seconds, label, during=lambda: None):
    began = time.process_time()
    end = time.monotonic() + seconds
    while time.monotonic() < end:
        during()
        time.sleep(0.05)
    used = (time.process_time() - began) / seconds
    print(f"{label}: {used * 100:.1f}% of one core = {used * 100 / os.cpu_count():.2f}% of this {os.cpu_count()}-core machine")


cpu(5, "idle (hidden)")
model.heard(captions.words_from_text("what is on my screen"))
look.now.sight = "on"
for state in ("listening", "thinking", "speaking"):
    look.now.state = state

    def wiggle():
        look.now.mic = 0.01 + 0.02 * (time.monotonic() % 1)
        look.now.voice([0.05 * (time.monotonic() % 1)] * 1600, 16000)
    cpu(5, f"active, {state}", wiggle)
assert bar.window.shown, "the bar is not showing"
assert winfocus.front() == front, f"the bar took the focus (front window now: {sight.foreground_title()})"
print("the bar showed and did not take the focus")
bar.close()
