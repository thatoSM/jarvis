"""Routines: a name and a list of commands Jarvis already understands, saved in data\\routines.json (edit it in Notepad).
Each step goes through the same checks as when you say it. Passwords are never stored.
A routine can have a time ("every morning, open youtube and tell me the weather"). It runs while Jarvis is on; if he was off at
that time, it runs when he starts, up to 5 hours late. A question in a step is looked up in the background (jarvis/jobs.py)."""
import json
import re
import threading
from datetime import datetime, timedelta

from . import config
from . import result as res

SECRET = re.compile(r"\b(password|passcode|pin|otp|cvv|token|api key|secret)\b", re.I)
MAX_STEPS = 10
_running = {"on": False}
PERIODS = {"morning": "07:00", "afternoon": "14:00", "evening": "18:00", "night": "21:00", "day": "09:00", "weekday": "07:00", "week": "09:00"}
REPEATS = ("day", "weekday", "week")
LATE_HOURS = 5
STEP_START = r"(?:open|launch|start|play|show|run|tell|give|check|read|find|look|search|summari[sz]e|what|who|when|where|how)\b"
QUESTION = re.compile(r"(?:tell|give|check|read|find out|find|look up|search|summari[sz]e|what|who|when|where|how)\b", re.I)
# nothing with a time may do what cannot be taken back: nobody may be there to say no
UNATTENDED_NO = re.compile(r"\b(?:delete|remove|erase|empty|forget|format|send|post|reply|buy|order|pay|install|uninstall|shut ?down|restart|log ?off)\b", re.I)
_stop, _thread = threading.Event(), None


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


def _steps(entry):
    return entry["steps"] if isinstance(entry, dict) else entry


def create(name, steps, at="", every=""):
    steps = [s.strip(" .") for s in re.split(rf",|\bthen\b|\band (?={STEP_START})", steps) if s.strip(" .")][:MAX_STEPS]
    if not name or not steps:
        return _say(res.failed, "A routine needs a name and at least one step.", "empty")
    if any(SECRET.search(s) for s in steps):
        return _say(res.refused, "I never store passwords or codes, so I did not save that.", "not_allowed")
    entry = steps
    if at or every:
        every = every or "day"
        try:
            at = f"{datetime.strptime(at, '%H:%M'):%H:%M}"
        except ValueError:
            return _say(res.asked, "What time should it run?")
        if every not in REPEATS:
            return _say(res.asked, "Every day, every weekday or every week?")
        if any(UNATTENDED_NO.search(s) for s in steps):
            return _say(res.refused, "A routine that runs by itself cannot delete, send, buy, install or shut anything down, so I did not save it.", "not_allowed")
        now = datetime.now()
        # already past today: the first run is the next one, not right now
        entry = {"steps": steps, "at": at, "every": every, "day": now.weekday(), "last": f"{now:%Y-%m-%d}" if at <= f"{now:%H:%M}" else ""}
    routines = load()
    replaced = name in routines
    routines[name] = entry
    save(routines)
    count = f"{len(steps)} step{'' if len(steps) == 1 else 's'}"
    line = f"{'Replaced' if replaced else 'Saved'} the {name} routine with {count}."
    if isinstance(entry, dict):
        line += f" It runs every {every} at {at} while I'm on."
    return _say(res.ok, line, "saved the file")


def _due(entry, now) -> bool:
    if not isinstance(entry, dict) or entry.get("last") == f"{now:%Y-%m-%d}":
        return False
    if (entry["every"] == "weekday" and now.weekday() > 4) or (entry["every"] == "week" and now.weekday() != entry.get("day")):
        return False
    hour, minute = map(int, entry["at"].split(":"))
    planned = now.replace(hour=hour, minute=minute, second=0, microsecond=0)
    return planned <= now <= planned + timedelta(hours=LATE_HOURS)


def run_due(now=None):
    """Run every routine whose time has come and say how it went."""
    from .tools import timers
    now = now or datetime.now()
    for name in list(load()):
        routines = load()
        try:
            if not _due(routines.get(name), now):
                continue
            routines[name]["last"] = f"{now:%Y-%m-%d}"
            save(routines)  # before it runs: a crash must not repeat it for ever
            timers._notify(f"Your {name} routine. {run(name)}")
        except Exception as err:
            print(f"(routine {name} could not run: {err})")


def start():
    global _thread
    if config.UNDER_TEST or (_thread and _thread.is_alive()):
        return
    _stop.clear()

    def loop():
        while not _stop.wait(20):
            run_due()
    _thread = threading.Thread(target=loop, daemon=True, name="routines")
    _thread.start()


def shutdown():
    _stop.set()


def run(name):
    from . import checkpoint, jobs, localcmd
    entry = load().get(name)
    steps = None if entry is None else _steps(entry)
    if steps is None:
        return _say(res.failed, f"I have no routine called {name}.", "not found", "routines file")
    if _running["on"]:
        return _say(res.refused, "A routine cannot run another routine.", "not_allowed")
    _running["on"] = True
    said, questions = [], []
    try:
        for step in steps:
            reply = localcmd.try_local(step)
            if reply is None and QUESTION.match(step):
                questions.append(step)
                continue
            if reply is None:
                said.append(f"I do not know how to {step}, so I stopped there.")
                return _say(res.partial if len(said) > 1 else res.failed, " ".join(said), "unknown step", "the steps")
            said.append(checkpoint.local(reply))
            if isinstance(reply, res.Result) and reply.status in (res.FAILED, res.REFUSED):
                return _say(res.partial if len(said) > 1 else res.failed, " ".join(said), "a step did not work", "each step")
    finally:
        _running["on"] = False
    if questions:
        asked = "; ".join(questions)
        if jobs.start(asked, deep=False, minutes=5) is None:
            return _say(res.partial, " ".join(said + [f"Too many jobs are waiting, so I did not look up: {asked}."]), "too many jobs", "each step")
        said.append("I'm looking the rest up and will tell you.")
    return _say(res.ok, " ".join(said), "each step")


def delete(name):
    routines = load()
    if routines.pop(name, None) is None:
        return _say(res.failed, f"I have no routine called {name}.", "not found", "routines file")
    save(routines)
    return _say(res.ok, f"Deleted the {name} routine.", "saved the file")


def _clock(said, period):
    """"7", "7:30", "6 pm" as HH:MM; with no am or pm, "evening at 7" is 19:00."""
    m = re.fullmatch(r"(\d{1,2})(?:[:. ]?(\d\d))?\s*([ap])?\.?(?:m\.?)?", said.strip(), re.I)
    if not m:
        return ""
    hour, half = int(m.group(1)), (m.group(3) or "").lower()
    if hour < 12 and (half == "p" or (not half and period in ("afternoon", "evening", "night"))):
        hour += 12
    elif hour == 12 and half == "a":
        hour = 0
    return f"{hour:02d}:{int(m.group(2) or 0):02d}"


def job(t: str, original: str = ""):
    m = re.match(r"\W*(?:(?:hey )?jarvis\W+)?(?:every|each) (morning|afternoon|evening|night|weekday|week|day)"
                 r"(?:,? at (\d{1,2}(?:[:. ]?\d\d)?(?:\s*[ap]\.?m\.?)?))?,?\s+(?:please )?(" + STEP_START + r".*)$", original.strip(), re.I)
    if m:
        period = m.group(1).lower()
        at = _clock(m.group(2), period) if m.group(2) else PERIODS[period]
        every = period if period in REPEATS else "day"
        return lambda: create(period, m.group(3).lower().rstrip(".!"), at, every)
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
        names = ", ".join(n + (f" at {e['at']} every {e['every']}" if isinstance(e, dict) else "") for n, e in load().items()) or "none"
        return lambda: _say(res.ok, f"Your routines: {names}.", "the routines file")
    return None


def try_local(t: str, original: str = ""):
    """Do it, or None when the words are not for this feature."""
    todo = job(t, original)
    return todo() if todo else None
