"""Timers and reminders that work with no internet. They are kept in data/timers.json, so a restart does not lose them: what ended
while Jarvis was off is said when he is back. When one ends, `_notify` is called; main replaces it with "print it and say it"."""
import json
import threading
import time
from datetime import datetime, timedelta

from .. import actionlog, config, quiet
from .. import result as res

MAX_SECONDS = 366 * 24 * 3600
REPEATS = {"day": 1, "week": 7}
LOOK_AGAIN = 30.0  # WHY not one long wait: a PC that slept would ring late. The clock on the wall is what counts
FILE = config.DATA_DIR / "timers.json"
_timers = {}  # number -> {"label", "ends", "timer", "open", "at", "every"}; "at" = you named a clock time, so it is a reminder; "urgent" rings in quiet time
_lock = threading.RLock()  # cancel_timer calls list_timers while holding it: a plain Lock deadlocked with 2 timers
_next = [1]
_notify = print


def set_notifier(fn) -> None:
    global _notify
    _notify = fn


def _save():
    """Call it with the lock held."""
    kept = [{k: e[k] for k in ("label", "ends", "open", "at", "every", "urgent")} for e in _timers.values()]
    try:
        FILE.parent.mkdir(parents=True, exist_ok=True)
        new = FILE.with_suffix(".new")
        new.write_text(json.dumps(kept), encoding="utf-8")
        new.replace(FILE)  # all or nothing: a crash half way leaves the old list
    except OSError as err:
        print(f"(timers could not be saved: {err})")


def _start(label, ends, url, at, every="", urgent=False):
    with _lock:
        number = _next[0]
        _next[0] += 1
        _timers[number] = {"label": label, "ends": ends, "open": url, "at": at, "every": every, "urgent": urgent}
        _wait(number)
        _save()
    return number


def _wait(number):
    entry = _timers[number]
    entry["timer"] = threading.Timer(min(LOOK_AGAIN, max(0.0, entry["ends"] - time.time())), _look, args=(number,))
    entry["timer"].daemon = True  # never keeps Jarvis alive at exit
    entry["timer"].start()


def _look(number):
    with _lock:
        if number not in _timers:
            return
        if _timers[number]["ends"] - time.time() > 0.05:
            return _wait(number)
    _fire(number)


def restore() -> None:
    """At start-up: go on with the timers that were running, and say the ones that ended while Jarvis was off."""
    try:
        kept = json.loads(FILE.read_text(encoding="utf-8"))
        kept = [(str(e["label"]), float(e["ends"]), str(e["open"]), bool(e["at"]), str(e["every"]), bool(e.get("urgent"))) for e in kept]
    except (OSError, ValueError, TypeError, KeyError):
        return  # none, or a damaged file
    missed = [f"{label or 'a timer'} at {_say_clock(ends)}" for label, ends, *_ in kept if ends <= time.time()]
    loud = any(urgent and ends <= time.time() for _, ends, _, _, _, urgent in kept)
    for label, ends, url, at, every, urgent in kept:
        if ends > time.time() or every:
            _start(label, _next_time(ends, every), url, at, every, urgent)
    with _lock:
        _save()
    if missed:
        _say("While I was off, you missed: " + ", and ".join(missed) + ".", loud)


def _say(text, urgent):
    if urgent:
        with quiet.urgent():
            _notify(text)
    else:
        _notify(text)


def _fire(number):
    with _lock:
        entry = _timers.pop(number, None)
        _save()
    if entry:
        if entry["every"]:
            _start(entry["label"], _next_time(entry["ends"], entry["every"]), entry["open"], entry["at"], entry["every"], entry.get("urgent", False))
        url, label = entry["open"], entry["label"]
        done = f"Reminder: {label}." if entry["at"] and label else f"Your {label} timer is done." if label else "Your timer is done."
        _say(done + (" Opening it now." if url else ""), entry.get("urgent"))
        if url:
            from .apps import open_website  # WHY late import: apps is a sibling tool module
            try:
                print(open_website(url))
            except Exception as err:
                print(f"(timer could not open {url}: {err})")


def _next_time(ends, every):
    """The first time after now that a repeating reminder rings. Counted in days, so summer time does not shift it."""
    when = datetime.fromtimestamp(ends)
    while every and when.timestamp() <= time.time():
        when += timedelta(days=REPEATS[every])
    return when.timestamp()


def _clock_time(at):
    """When "07:30" or "2026-05-01 07:30" is next, in seconds since 1970. None = not a time."""
    now = datetime.now()
    try:
        return datetime.strptime(at, "%Y-%m-%d %H:%M").timestamp()
    except ValueError:
        pass
    try:
        when = datetime.combine(now.date(), datetime.strptime(at, "%H:%M").time())
    except ValueError:
        return None
    return (when if when > now else when + timedelta(days=1)).timestamp()


def _say_clock(ends):
    when, today = datetime.fromtimestamp(ends), datetime.now().date()
    day = {0: "", 1: " tomorrow", -1: " yesterday"}.get((when.date() - today).days, f" on {when:%A} {when.day} {when:%B}")
    return f"{when:%H:%M}{day}"


def _say_duration(seconds):
    seconds = int(round(seconds))
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    parts = [f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second")) if n]
    return " ".join(parts) or "0 seconds"


def set_timer(minutes: float = 0, seconds: float = 0, label: str = "", then_open_website: str = "", at: str = "", every: str = "", urgent: bool = False) -> str:
    """Start a countdown timer, or a reminder at a clock time (at). Jarvis says out loud when it ends. It can then
    open one website and nothing else.

    Args:
        minutes: How many minutes, for example 0.5.
        seconds: How many extra seconds.
        label: Its name, or what to remind the user of ('call the dentist').
        then_open_website: Full address (https://...) to open when it ends.
        at: Instead of minutes: HH:MM or YYYY-MM-DD HH:MM. Call get_time first for 'tomorrow' or a weekday.
        every: 'day' or 'week' repeats a reminder that has a clock time.
        urgent: Only if the user says it is urgent: it is heard even in quiet hours or do not disturb.
    """
    label, at, total = label.strip(), at.strip(), float(minutes) * 60 + float(seconds)
    ends = _clock_time(at) if at else time.time() + total
    if ends is None:
        return res.asked(f"{at!r} is not a time I can use: give HH:MM or YYYY-MM-DD HH:MM.", say="What time should I remind you?")
    if ends - time.time() < 0.5:
        return res.asked("That time has passed. Ask which time they mean." if at else "Tell me how long, for example 10 minutes.",
                         say="That time has already passed. When should it be?" if at else "")
    if ends - time.time() > MAX_SECONDS:
        return res.failed("Timers can be at most a year.", "too_long")
    every = every.strip().lower()
    if every and (every not in REPEATS or not at):
        return res.asked("A repeat is every day or every week, at a clock time.", say="Should that be every day or every week, and at what time?")
    url = then_open_website.strip()
    if url:
        from .apps import _check_url
        if problem := _check_url(url):
            return res.refused(problem + " The timer was not set.", "bad_address", say=problem + " The timer was not set.")
    number = _start(label, ends, url, bool(at), every, bool(urgent))
    name, then = f" called {label}" if label else "", f" It will open {url} when it ends." if url else ""
    said = f"Reminder{name} set for {_say_clock(ends)}{f', and every {every} after that' if every else ''}." if at else f"Timer{name} set for {_say_duration(total)}."
    if urgent:
        said += " It is marked urgent."
    actionlog.record(said[0].lower() + said[1:-1], undo=lambda: cancel_number(number))
    return res.ok(said + then, "the countdown started", say=said)


def any_running() -> bool:
    return bool(_timers)


def mark_urgent(label: str = ""):
    """The reminder with that name (or the newest one) is heard even in quiet time."""
    with _lock:
        matches = [n for n, e in _timers.items() if label.lower() in e["label"].lower()]
        if not matches or (label and len(matches) > 1):
            return res.asked("Which reminder? " + list_timers(), say="Which reminder should be urgent?")
        entry = _timers[max(matches)]
        entry["urgent"] = True
        _save()
    line = f"Marked {entry['label'] or 'the timer'} as urgent."
    return res.ok(line, "saved the timer list", say=line)


def newest_number() -> int:
    return _next[0] - 1


def cancel_number(number) -> None:
    """Cancel one timer by its number (used to undo a timer that was just set)."""
    with _lock:
        entry = _timers.pop(number, None)
        _save()
    if entry:
        entry["timer"].cancel()


def list_timers() -> str:
    """List the running timers and how long each has left."""
    with _lock:
        entries = sorted(_timers.items())
    if not entries:
        return res.ok("No timers are running.", "the timer list")
    left = "; ".join(f"{e['label'] or 'timer ' + str(n)}: " + (f"at {_say_clock(e['ends'])}{' and every ' + e['every'] if e['every'] else ''}" if e["at"] else f"{_say_duration(max(0, e['ends'] - time.time()))} left") for n, e in entries)
    return res.ok(left, "the timer list", say=left)


def cancel_timer(label: str = "") -> str:
    """Cancel a timer by its label, or the only running timer if there is just one.

    Args:
        label: The timer's name (or leave empty if only one is running).
    """
    with _lock:
        matches = [n for n, e in _timers.items() if label.strip().lower() in e["label"].lower()] if label.strip() else list(_timers)
        if len(matches) != 1:
            if not _timers:
                return res.failed("No timers are running.", "not_found")
            return res.asked("Which timer? " + list_timers(), say="Which timer: " + list_timers() + "?")
        entry = _timers.pop(matches[0])
        _save()
    entry["timer"].cancel()
    return res.ok(f"Cancelled the {entry['label'] or 'timer'}.", "removed from the timer list")
