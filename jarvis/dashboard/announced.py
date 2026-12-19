"""Remembers the last urgent line that was spoken, so a restart (autostart brings Jarvis back after a crash) does not
read the same bad news again a minute later. Best effort: any file problem just means "speak it"."""
import json
import time

from .. import config

PATH = config.ROOT / "data" / "dashboard_announced.json"


def should_speak(text, repeat_hours, path=None, now=None):
    path, now = path or PATH, now if now is not None else time.time()
    try:
        last = json.loads(path.read_text(encoding="utf-8"))
        if last.get("text") == text and now - last.get("at", 0) < repeat_hours * 3600:
            return False
    except (OSError, ValueError):
        pass
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"text": text, "at": now}), encoding="utf-8")
    except OSError:
        pass
    return True
