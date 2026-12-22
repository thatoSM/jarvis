"""What Jarvis is doing right now, as one word in data/state.txt: idle, listening, thinking or speaking.
The tray icon lives in another process (the autostart supervisor, jarvis/autostart.py), so it reads this file.
Colours: idle = grey, listening = green, thinking = blue, speaking = orange,
reconnecting = amber. Never raises: a status light must not stop Jarvis."""
import os
import time
from pathlib import Path

from . import config

PATH = Path(os.getenv("JARVIS_STATE_FILE") or config.ROOT / "data" / "state.txt")
STATES = ("idle", "listening", "thinking", "speaking", "reconnecting")
_last = None


def publish(state, path=None):
    """Write the state if it changed. Written to a temp file and renamed, so the tray never reads half a word."""
    global _last
    if state not in STATES or state == _last:
        return
    _last = state
    path = Path(path or PATH)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp")
        tmp.write_text(state, encoding="utf-8")
        os.replace(tmp, path)
    except OSError:
        pass


def read(path=None, max_age=None):
    """The last published state, or None when there is none (or it is older than max_age seconds)."""
    path = Path(path or PATH)
    try:
        if max_age is not None and time.time() - path.stat().st_mtime > max_age:
            return None
        text = path.read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return text if text in STATES else None


def clear(path=None):
    """Called by the supervisor when it starts or restarts Jarvis, so an old state cannot show on the new run."""
    global _last
    _last = None
    try:
        Path(path or PATH).unlink()
    except OSError:
        pass
