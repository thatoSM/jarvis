"""What Jarvis did, newest last, with a way to undo it where one exists.

Kept in memory only. ACTION_LOG=1 also writes data/actions.jsonl (OFF by default, local, "delete my logs" removes it)."""
import json
import time

from . import config

_actions = []  # [when, what, undo, why_not]
KEEP = 100


def record(what, undo=None, cannot=""):
    _actions.append([time.strftime("%H:%M"), what, undo, cannot])
    del _actions[:-KEEP]
    if config.ACTION_LOG:
        try:
            config.ACTION_LOG_FILE.parent.mkdir(parents=True, exist_ok=True)
            with open(config.ACTION_LOG_FILE, "a", encoding="utf-8") as f:
                f.write(json.dumps({"time": time.strftime("%Y-%m-%d %H:%M:%S"), "what": what}) + "\n")
        except OSError:
            pass  # a log problem never stops an action


def recent(count=5):
    if not _actions:
        return "I have not done anything since I started."
    return "Most recent first: " + "; ".join(f"{when} {what}" for when, what, _u, _c in reversed(_actions[-count:])) + "."


def undo():
    """Undo the newest thing, or say why it cannot be undone."""
    if not _actions:
        return "There is nothing to undo."
    _when, what, fn, cannot = _actions.pop()
    if fn is None:
        return cannot or f"I cannot undo this one: {what}."
    fn()
    return f"Undone: {what}."


def clear():
    _actions.clear()
