"""Timers that work with no internet. They live in memory (a thread each), so they are lost if Jarvis restarts:
the answer says so. When one ends, `_notify` is called; main replaces it with "print it and say it out loud"."""
import threading
import time

from .. import actionlog
from .. import result as res

MAX_SECONDS = 24 * 3600
_timers = {}  # number -> {"label", "ends", "timer"}
_lock = threading.RLock()  # cancel_timer calls list_timers while holding it: a plain Lock deadlocked with 2 timers
_next = [1]
_notify = print


def set_notifier(fn) -> None:
    global _notify
    _notify = fn


def _fire(number):
    with _lock:
        entry = _timers.pop(number, None)
    if entry:
        url = entry.get("open")
        done = f"Your {entry['label']} timer is done." if entry["label"] else "Your timer is done."
        _notify(done + (" Opening it now." if url else ""))
        if url:
            from .apps import open_website  # WHY late import: apps is a sibling tool module
            try:
                print(open_website(url))
            except Exception as err:
                print(f"(timer could not open {url}: {err})")


def _say_duration(seconds):
    seconds = int(round(seconds))
    minutes, secs = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    parts = [f"{n} {unit}{'' if n == 1 else 's'}" for n, unit in ((hours, "hour"), (minutes, "minute"), (secs, "second")) if n]
    return " ".join(parts) or "0 seconds"


def set_timer(minutes: float = 0, seconds: float = 0, label: str = "", then_open_website: str = "") -> str:
    """Start a countdown timer. Jarvis says out loud when it ends. Works without internet. A timer can also open one web page when it ends (then_open_website). It cannot do anything else: no clicking, typing or other apps.

    Args:
        minutes: How many minutes (can be a fraction, e.g. 0.5).
        seconds: How many extra seconds.
        label: Optional name such as 'pasta'.
        then_open_website: Optional full address (https://...) to open in the browser when the timer ends, for example https://www.youtube.com.
    """
    total = float(minutes) * 60 + float(seconds)
    if total < 1:
        return res.asked("Tell me how long, for example 10 minutes.")
    if total > MAX_SECONDS:
        return res.failed("Timers can be at most 24 hours.", "too_long")
    url = then_open_website.strip()
    if url:
        from .apps import _check_url
        if problem := _check_url(url):
            return res.refused(problem + " The timer was not set.", "bad_address", say=problem + " The timer was not set.")
    with _lock:
        number = _next[0]
        _next[0] += 1
        timer = threading.Timer(total, _fire, args=(number,))
        timer.daemon = True  # never keeps Jarvis alive at exit
        _timers[number] = {"label": label.strip(), "ends": time.time() + total, "timer": timer, "open": url}
    timer.start()
    actionlog.record(f"set a timer for {_say_duration(total)}", undo=lambda: cancel_number(number))
    name = f" called {label.strip()}" if label.strip() else ""
    then = f" It will open {url} when it ends." if url else ""
    return res.ok(f"Timer{name} set for {_say_duration(total)}.{then} (Timers are forgotten if Jarvis restarts.)", "the countdown started",
                  say=f"Timer{name} set for {_say_duration(total)}.")


def newest_number() -> int:
    return _next[0] - 1


def cancel_number(number) -> None:
    """Cancel one timer by its number (used to undo a timer that was just set)."""
    with _lock:
        entry = _timers.pop(number, None)
    if entry:
        entry["timer"].cancel()


def list_timers() -> str:
    """List the running timers and how long each has left."""
    with _lock:
        entries = sorted(_timers.items())
    if not entries:
        return res.ok("No timers are running.", "the timer list")
    left = "; ".join(f"{e['label'] or 'timer ' + str(n)}: {_say_duration(max(0, e['ends'] - time.time()))} left" for n, e in entries)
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
    entry["timer"].cancel()
    return res.ok(f"Cancelled the {entry['label'] or 'timer'}.", "removed from the timer list")
