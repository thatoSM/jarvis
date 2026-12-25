"""A real "when X appears, do Y": a thread looks at the open windows once a second, does the one job and reports back.
It outlives the conversation. Like a timer it lives in memory, so it is lost if Jarvis restarts: the answer says so.
It only ever asks a window to close (the program can still ask about unsaved work); it never ends a process or a service."""
import threading
import time

from .. import actionlog, myrules, windowcmd
from .. import result as res
from . import timers

LIMIT_SECONDS, EVERY, MAX_WATCHES = 2 * 3600, 1.0, 5
_watches = {}  # number -> {"appears", "close", "ends", "stop"}
_lock = threading.Lock()
_next = [1]


def _step(watch, now) -> str:
    """"" while still waiting, else the report to say: the window appeared, or time ran out."""
    appears, close = watch["appears"], watch["close"]
    if windowcmd.find(appears) is None:
        return "" if now < watch["ends"] else f"I stopped watching for {appears}: it did not appear in two hours."
    if not close:
        return f"{appears} is open now."
    window = windowcmd.find(close)
    if window is None:
        return f"{appears} is open. {close} was already closed."
    if why := windowcmd._blocked():
        return f"{appears} is open, but I did not close {close}. {why}"
    if myrules.unsaved(window[1]):
        return f"{appears} is open, but I did not close {close}: it has unsaved work."
    if windowcmd.shut(window[0]):
        actionlog.record(f"closed {window[1][:40]}", cannot="Open it again yourself.")
        return f"{appears} is open, so I closed {close}."
    return f"{appears} is open. I asked {close} to close, but it is still open."


def _run(number):
    while True:
        with _lock:
            watch = _watches.get(number)
        if watch is None or watch["stop"].wait(EVERY):
            return
        try:
            report = _step(watch, time.monotonic())
        except Exception as err:
            report = f"I could not keep watching for {watch['appears']}: {type(err).__name__}."
        if report:
            with _lock:
                if _watches.pop(number, None) is None:
                    return  # stopped while it was looking
            timers._notify(report)
            return


def _start(appears: str, close: str):
    appears, close = appears.strip().lower(), close.strip().lower()
    if len(appears) < 3:
        return res.asked("Which window should I wait for?", say="Which window should I wait for?")
    if windowcmd.find(appears) is not None:
        line = f"{appears} is already open, so there is nothing to wait for."
        return res.failed(line, "already_open", say=line)
    with _lock:
        if len(_watches) >= MAX_WATCHES:
            line = "I am already watching for five things. Tell me to stop watching first."
            return res.failed(line, "too_many", say=line)
        number = _next[0]
        _next[0] += 1
        _watches[number] = {"appears": appears, "close": close, "ends": time.monotonic() + LIMIT_SECONDS, "stop": threading.Event()}
    threading.Thread(target=_run, args=(number,), daemon=True, name="window-watch").start()
    actionlog.record(f"started watching for {appears}", undo=lambda: _cancel(number))
    job = f"close {close}" if close else "tell you"
    line = f"I'm watching. When {appears} opens I'll {job}."
    return res.ok(f"{line} (Forgotten if Jarvis restarts.)", "the watcher started", say=line)


def _cancel(number):
    with _lock:
        watch = _watches.pop(number, None)
    if watch:
        watch["stop"].set()


def tell_when_appears(window: str) -> str:
    """Wait in the background for a window to open and then say so. It can only watch for a window, not for a download, a video or anything else.

    Args:
        window: The name of the app or window to wait for, for example "League of Legends".
    """
    return _start(window, "")


def close_when_appears(window: str, close: str) -> str:
    """Wait in the background for a window to open, then close another window and say so. Only closing: it cannot click, type or open anything.

    Args:
        window: The name of the app or window to wait for, for example "League of Legends".
        close: The name of the window to close then, for example "Riot Client".
    """
    if len(close.strip()) < 3:
        return res.asked("Which window should I close then?", say="Which window should I close then?")
    return _start(window, close)


def stop_watching_windows() -> str:
    """Stop every background wait started by tell_when_appears or close_when_appears."""
    with _lock:
        numbers = list(_watches)
    for number in numbers:
        _cancel(number)
    line = "I stopped watching." if numbers else "I wasn't watching for anything."
    return res.ok(line, "the list of watches", say=line)
