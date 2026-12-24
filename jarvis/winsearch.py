"""Open something through Windows' own search, with the keyboard only (no screen coordinates): Windows key, type, check
the top result, Enter. The backup for open_app when an app is not on the Start Menu list or did not appear."""
import sys
import time

from . import myrules, names, sight, uia, winfocus
from . import result as res

SEARCH_TITLES = ("search", "start")


def _keys():
    from pynput.keyboard import Controller, Key  # imported late: needs a desktop
    return Controller(), Key


NOT_OPENED = "I did not press Enter or open anything."


def refusal():
    words = myrules.never_input(sight.foreground_title())
    return res.refused(words, "person_game", words) if words else None


def press(name: str) -> None:
    if refusal():
        return
    keyboard, Key = _keys()
    key = {"win": Key.cmd, "enter": Key.enter, "esc": Key.esc}[name]
    keyboard.press(key)
    keyboard.release(key)


def type_text(text: str) -> None:
    if refusal():
        return
    keyboard, _Key = _keys()
    keyboard.type(text)


def chord(keys: str) -> None:
    """'ctrl+v', 'ctrl+a' or 'enter'."""
    if refusal():
        return
    keyboard, Key = _keys()
    *held, last = keys.split("+")
    key = Key.enter if last == "enter" else last
    for name in held:
        keyboard.press(getattr(Key, name))
    try:
        keyboard.press(key)
        keyboard.release(key)
    finally:
        for name in reversed(held):
            keyboard.release(getattr(Key, name))


def search_is_open(wait=2.0, sleep=time.sleep) -> bool:
    end = time.monotonic() + wait
    while True:
        if (sight.foreground_title() or "").strip().lower() in SEARCH_TITLES:
            return True
        if time.monotonic() >= end:
            return False
        sleep(0.1)


def installed_app(found: str) -> bool:
    """True when a search result is an app on this PC (never a web result, a file or "See more search results")."""
    low = found.lower().replace("\u200b", "").strip()
    if "search result" in low or "web" in low.split():
        return False
    title = names.key(low.split(",")[0])  # results read like "Character Map, App"
    return any(names.key(app) == title for app in names.installed())


def bring_up(sleep=time.sleep) -> bool:
    """Windows search in front. WHY the check: pressing the Windows key on an open search box closes it."""
    if (sight.foreground_title() or "").strip().lower() in SEARCH_TITLES:
        return True
    press("win")
    return search_is_open(sleep=sleep)


def type_only(text: str, sleep=time.sleep) -> str:
    """Put text in the Windows search box and stop there."""
    if refused := refusal():
        return refused
    if not bring_up(sleep):
        return res.failed("Nothing was typed: Windows search did not come up.", "no_search")
    type_text(text)
    if not read_back(text, sleep):
        return res.unconfirmed(f"I could not confirm that {text!r} is in the search box, so do not say it was typed. {NOT_OPENED}", "not_read_back",
                               say="I could not confirm that it is in the search box.")
    return res.ok(f"Typed {text!r} in Windows search. {NOT_OPENED}", "read back from the search box")


def read_back(text: str, sleep=time.sleep, tries=4) -> bool:
    """True when the box with the cursor really holds the words (asked of Windows, not assumed)."""
    wanted = " ".join(text.lower().split())
    for _ in range(tries):
        sleep(0.5)
        box = uia.focused()
        if box and wanted in " ".join(box.get("text", "").lower().replace("\u200b", "").split()):
            return True
    return False


def top_result(query: str):
    """The name of the first search result that is an installed app matching the query, else None."""
    from .tools import pc
    pc._read_screen(False, pc.LOOK_CHARS)
    words = query.lower().split()
    for _x, _y, kind, name, _extra, window in pc._elements:
        if kind != "edit" and window.strip().lower() in SEARCH_TITLES and all(w in name.lower() for w in words) and installed_app(name):
            return name
    return None


def run(query: str, sleep=time.sleep) -> str:
    if refused := refusal():
        return refused
    before = {h for h, _t in winfocus.windows()}
    elevated = ""
    if not bring_up(sleep):
        from . import health
        if health.window_is_elevated():
            elevated = " The window in front runs as administrator and blocked it: minimise it and ask again."
        return res.failed("Nothing was opened: Windows search did not come up." + elevated, "no_search")
    type_text(query)
    sleep(1.0)
    found = top_result(query)
    if found is None:
        press("esc")
        return res.failed(f"Nothing was opened: there is no installed app called {query!r} in Windows search, so I did not press Enter.", "not_found", "the search results")
    press("enter")
    for _ in range(60):
        sleep(0.1)
        new = [t for h, t in winfocus.windows() if h not in before and t.strip().lower() not in SEARCH_TITLES]
        if new or sys.platform != "win32":
            return res.ok(f"Opened {found}.", "a new window appeared")
    return res.unconfirmed(f"I pressed Enter on {found}, but no new window appeared, so I cannot say it opened.", "no_window")
