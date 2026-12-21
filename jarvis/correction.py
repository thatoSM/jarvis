""""No, I said X": drop what was asked, undo the last simple command if that is possible, and do X."""
import re

from . import actionlog

_PATTERN = re.compile(r"^\s*(?:(?:no|nope|not that|jarvis|hey)\b[\s,.!-]*)+(?:i\s+(?:said|meant)|i\s+was\s+saying)\s+(.+?)[\s.!?]*$", re.I)

last_command = ""  # the words of the last simple command that ran
_undo = None  # (function or None, what to say when it cannot be undone)


def parse(text):
    """X from "no, I said X", or None."""
    m = _PATTERN.match(text or "")
    return m.group(1).strip() if m else None


def did(command, undo=None, cannot="", log=True):
    """log=False when the tool itself already recorded the action in the history."""
    global last_command, _undo
    last_command, _undo = command, (undo, cannot)
    if log:
        actionlog.record(command, undo, cannot)


def undo():
    """What was undone (or why not), in one sentence; "" when there was nothing."""
    global _undo
    if _undo is None:
        return ""
    fn, cannot = _undo
    _undo = None
    if fn is None:
        return cannot
    fn()
    return "Undone."
