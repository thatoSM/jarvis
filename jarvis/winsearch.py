"""Open something through Windows' own search, with the keyboard only (no screen coordinates): Windows key, type, check
the top result, Enter. The backup for open_app when an app is not on the Start Menu list or did not appear."""
import sys
import time

from . import sight, winfocus

SEARCH_TITLES = ("search", "start")


def _keys():
    from pynput.keyboard import Controller, Key  # imported late: needs a desktop
    return Controller(), Key


def press(name: str) -> None:
    keyboard, Key = _keys()
    key = {"win": Key.cmd, "enter": Key.enter, "esc": Key.esc}[name]
    keyboard.press(key)
    keyboard.release(key)


def type_text(text: str) -> None:
    keyboard, _Key = _keys()
    keyboard.type(text)


def search_is_open(wait=2.0, sleep=time.sleep) -> bool:
    end = time.monotonic() + wait
    while True:
        if (sight.foreground_title() or "").strip().lower() in SEARCH_TITLES:
            return True
        if time.monotonic() >= end:
            return False
        sleep(0.1)


def top_result(query: str):
    """The name of the first search result that matches the query, else None."""
    from .tools import pc
    pc._read_screen(False, pc.LOOK_CHARS)
    words = query.lower().split()
    for _x, _y, kind, name, _extra, window in pc._elements:
        if kind != "edit" and window.strip().lower() in SEARCH_TITLES and all(w in name.lower() for w in words):
            return name
    return None


def run(query: str, sleep=time.sleep) -> str:
    before = {h for h, _t in winfocus.windows()}
    elevated = ""
    press("win")
    if not search_is_open(sleep=sleep):
        from . import health
        if health.window_is_elevated():
            elevated = " The window in front runs as administrator and blocked it: minimise it and ask again."
        return "Nothing was opened: Windows search did not come up." + elevated
    type_text(query)
    sleep(1.0)
    found = top_result(query)
    if found is None:
        press("esc")
        return f"Nothing was opened: Windows search did not show {query!r}, so I did not press Enter."
    press("enter")
    for _ in range(60):
        sleep(0.1)
        new = [t for h, t in winfocus.windows() if h not in before and t.strip().lower() not in SEARCH_TITLES]
        if new or sys.platform != "win32":
            return f"Opened {found}."
    return f"I pressed Enter on {found}, but no new window appeared, so I cannot say it opened."
