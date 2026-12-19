"""One line per wake in data/wake-triggers.csv, so false wakes can be tuned from real numbers.
Columns: time, how (model = openWakeWord, words = Whisper heard "jarvis", interrupt = wake word while he spoke),
score (best openWakeWord score of that wait), threshold, frames in a row, gain, heard text.
Open it in Excel: wakes with a low score or odd text, at times nobody spoke, are the false ones. Raise WAKE_THRESHOLD then."""
import csv
import os
import time
from pathlib import Path

from . import config

PATH = Path(os.getenv("JARVIS_WAKE_LOG") or config.ROOT / "data" / "wake-triggers.csv")
HEADER = ["time", "how", "score", "threshold", "frames", "gain", "heard"]


def log_trigger(how, score, threshold, frames=0, gain=1.0, heard="", path=None):
    """Never raises: a full disk must not stop Jarvis hearing you."""
    if not config.WAKE_LOG:
        return
    path = Path(path or PATH)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        new = not path.exists()
        with open(path, "a", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            if new:
                w.writerow(HEADER)
            w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), how, f"{score:.2f}", threshold, frames, f"{gain:.1f}", heard])
    except OSError as err:
        print(f"(wake log failed: {err})")
