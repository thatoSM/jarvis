""""Record my failures": OFF unless RECORD_FAILURES=1. While on, the last 30 s of microphone sound is held in memory and nothing
is written until you correct him, in any words (jarvis/mistakes.py). Then that sound, the end of the log and what was said go to data/failures/ on this PC.
The folder is git-ignored, never sent anywhere, emptied after 30 days, and removed by "delete my logs"."""
import json
import shutil
import threading
import time
import wave
from collections import deque

import numpy as np

from . import config

SECONDS = 30
KEEP_DAYS = 30
RATE, BLOCK = 16000, 512
LOG_LINES = 120
_ring = deque(maxlen=SECONDS * RATE // BLOCK)


def folder():
    return config.DATA_DIR / "failures"


def feed(block):
    _ring.append(np.asarray(block, dtype=np.int16).tobytes())


def prune(now=None):
    """Delete saved failures older than 30 days."""
    limit = (time.time() if now is None else now) - KEEP_DAYS * 86400
    if not folder().is_dir():
        return
    for item in folder().iterdir():
        if item.is_dir() and item.stat().st_mtime < limit:
            shutil.rmtree(item, ignore_errors=True)


def start(mic):
    """Listen on the shared mic. Does nothing while the setting is off."""
    if not config.RECORD_FAILURES:
        return None
    prune()

    def run():
        try:
            with mic.listen("int16") as stream:
                while True:
                    feed(stream.read(BLOCK)[0].reshape(-1))
        except Exception as err:
            print(f"(failure recorder stopped: {err})")

    thread = threading.Thread(target=run, daemon=True, name="failure-ring")
    thread.start()
    print("(Recording failures is ON: tell him what was wrong to keep the last 30 seconds on this PC.)")
    return thread


def save(heard="", answered=""):
    from .logtee import LOG_PATH
    prune()
    out = folder() / time.strftime("%Y%m%d-%H%M%S")
    out.mkdir(parents=True, exist_ok=True)
    with wave.open(str(out / "last-30s.wav"), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(b"".join(list(_ring)))
    try:
        tail = LOG_PATH.read_text(encoding="utf-8", errors="replace").splitlines()[-LOG_LINES:]  # keys are already blanked in this log
    except OSError:
        tail = []
    (out / "log.txt").write_text("\n".join(tail) + "\n", encoding="utf-8")
    (out / "what.json").write_text(json.dumps({"heard": heard, "answered": answered}), encoding="utf-8")
    return out


def delete_all():
    if not folder().is_dir():
        return 0
    shutil.rmtree(folder(), ignore_errors=True)
    return 1
