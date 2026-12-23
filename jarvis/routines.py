"""Routines: a name and a list of commands Jarvis already understands, saved in data\\routines.json (edit it in Notepad).
Each step goes through the same checks as when you say it. Passwords are never stored."""
import json
import re

from . import config
from . import result as res

SECRET = re.compile(r"\b(password|passcode|pin|otp|cvv|token|api key|secret)\b", re.I)
MAX_STEPS = 10
_running = {"on": False}


def _say(maker, text, *more):
    return maker(text, *more, say=text)


def _file():
    return config.DATA_DIR / "routines.json"


def load() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save(routines):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(routines, indent=2), encoding="utf-8")


def create(name, steps):
    steps = [s.strip() for s in re.split(r",|\bthen\b", steps) if s.strip()][:MAX_STEPS]
    if any(SECRET.search(s) for s in steps):
        return _say(res.refused, "I never store passwords or codes, so I did not save that.", "not_allowed")
    routines = load()
    routines[name] = steps
    save(routines)
    return _say(res.ok, f"Saved the {name} routine with {len(steps)} steps.", "saved the file")


def run(name):
    from . import checkpoint, localcmd
    steps = load().get(name)
    if steps is None:
        return _say(res.failed, f"I have no routine called {name}.", "not found", "routines file")
    if _running["on"]:
        return _say(res.refused, "A routine cannot run another routine.", "not_allowed")
    _running["on"] = True
    said = []
    try:
        for step in steps:
            reply = localcmd.try_local(step)
            if reply is None:
                said.append(f"I do not know how to {step}, so I stopped there.")
                return _say(res.partial if len(said) > 1 else res.failed, " ".join(said), "unknown step", "the steps")
            said.append(checkpoint.local(reply))
            if isinstance(reply, res.Result) and reply.status in (res.FAILED, res.REFUSED):
                return _say(res.partial if len(said) > 1 else res.failed, " ".join(said), "a step did not work", "each step")
    finally:
        _running["on"] = False
    return _say(res.ok, " ".join(said), "each step")


def delete(name):
    routines = load()
    if routines.pop(name, None) is None:
        return _say(res.failed, f"I have no routine called {name}.", "not found", "routines file")
    save(routines)
    return _say(res.ok, f"Deleted the {name} routine.", "saved the file")


def job(t: str, original: str = ""):
    m = re.match(r"\W*(?:hey )?(?:jarvis\W+)?(?:create|make|save)(?: a)? routine (?:called )?([\w ]+?)\s*:\s*(.+)$", original.strip(), re.I)
    if m:
        return lambda: create(m.group(1).lower().strip(), m.group(2).lower().rstrip("."))
    m = re.fullmatch(r"(?:run|start|do)(?: the| my)? ([\w ]+?) routine", t)
    if m:
        return lambda: run(m.group(1))
    m = re.fullmatch(r"delete(?: the| my)? ([\w ]+?) routine", t)
    if m:
        return lambda: delete(m.group(1))
    if re.fullmatch(r"(?:list|what are)(?: my)? routines", t):
        names = ", ".join(load()) or "none"
        return lambda: _say(res.ok, f"Your routines: {names}.", "the routines file")
    return None


def try_local(t: str, original: str = ""):
    """Do it, or None when the words are not for this feature."""
    todo = job(t, original)
    return todo() if todo else None
