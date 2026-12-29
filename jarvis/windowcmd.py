""""Switch to Chrome", "minimise", "maximise Notepad", "close window": done by Windows itself, with no model.

A named window must be open, else these words are not a command and the model gets them. Closing always asks yes/no first
(the same rule as Alt+F4), and it only asks the window to close, so a program can still ask about unsaved work."""
import re
import sys
import time

from . import myrules, actionlog, config, confirm, health, identity, overlay, sight, winfocus
from . import result as res

SW_MAXIMISE, SW_MINIMISE, WM_CLOSE = 3, 6, 0x0010
ALIASES = {"vs code": "visual studio code", "note pad": "notepad"}
_THIS = r"(?:(?:this|the|that|my|current) )?"
_ASK = r"(?:(?:you can|can you|could you) )?"
_NOT_A_WINDOW = ("", "it", "this", "that", "tab", "all", "everything", "window", "the window", "program manager", "jarvis")


def find(name, anywhere=False):
    """(handle, title) of the front-most window of the app called `name`, else None. The app's own name is the last part of
    a title ("Page - Google Chrome"): a web page called "Notepad" is not Notepad, except for switching (anywhere)."""
    from .tools.apps import PROGRAM_NAMES  # closing knows a program by the same names as opening does
    name = re.sub(r"\.exe$", "", name.strip(), flags=re.I)
    name = ALIASES.get(name, PROGRAM_NAMES.get(name.lower(), name))
    if name in _NOT_A_WINDOW:
        return None
    wanted = re.compile(rf"(?<![a-z0-9]){re.escape(name)}(?![a-z0-9])")
    found = [(h, t, t.lower().replace("\u200b", "")) for h, t in winfocus.windows()]
    found = [f for f in found if not identity.own_window(f[2]) and f[2] != "program manager"]
    for handle, title, low in found:
        if wanted.search(re.split(r" [-\u2013\u2014] ", low)[-1]):
            return handle, title
    if anywhere:
        for handle, title, low in found:
            if wanted.search(low):
                return handle, title
    return None


def _user32():
    import ctypes
    return ctypes.windll.user32


def show(handle, how) -> bool:
    """Minimise or maximise, and True only when Windows says the window is now like that."""
    if sys.platform != "win32" or config.UNDER_TEST:
        return False
    user32 = _user32()
    user32.ShowWindow(handle, how)
    time.sleep(0.1)
    return bool(user32.IsIconic(handle) if how == SW_MINIMISE else user32.IsZoomed(handle))


def shut(handle) -> bool:
    """Ask the window to close; True when it is gone."""
    if sys.platform != "win32" or config.UNDER_TEST:
        return False
    user32 = _user32()
    user32.PostMessageW(handle, WM_CLOSE, 0, 0)
    end = time.monotonic() + 1.0
    while time.monotonic() < end:
        if not user32.IsWindow(handle) or not user32.IsWindowVisible(handle):
            return True
        time.sleep(0.05)
    return False


def _say(maker, text, *more):
    return maker(text, *more, say=text)


def _blocked():
    if overlay.show_me_on():
        return "Show-me mode is on, so I pressed nothing. Say stop show me and ask again."
    if health.screen_locked():
        return f"Nothing was done: {health.LOCKED}."
    return None


def _front():
    title = sight.foreground_title()
    handle = winfocus.front()
    if handle is None or title.strip().lower() in ("", "program manager") or identity.own_window(title):
        return None
    return handle, title


def _switch(window):
    if why := _blocked():
        return why
    handle, title = window
    if winfocus.raise_window(handle):
        actionlog.record(f"switched to {title[:40]}", cannot="Switch back yourself with Alt+Tab.")
        return _say(res.ok, f"Switched to {_short(title)}.", "the window in front")
    return _say(res.failed, f"Windows would not bring {_short(title)} to the front.", "not in front", "the window in front")


def _short(title):
    return re.split(r" [-\u2013\u2014] ", title)[-1][:40]


def _resize(window, how):
    if why := _blocked():
        return why
    window = window or _front()
    if window is None:
        return _say(res.failed, "There is no window in front to change.", "no window", "nothing")
    handle, title = window
    word = "Minimised" if how == SW_MINIMISE else "Maximised"
    if show(handle, how):
        actionlog.record(f"{word.lower()} {title[:40]}", cannot="Use the window's own buttons to put it back.")
        return _say(res.ok, f"{word} {_short(title)}.", "asked Windows for the window's state")
    return _say(res.failed, f"Windows did not change {_short(title)}.", "not changed", "the window's state")


def _close(window):
    if why := _blocked():
        return why
    window = window or _front()
    if window is None:
        return _say(res.failed, "There is no window in front, so I closed nothing.", "no window", "nothing")
    handle, title = window
    saved = ""
    if why := myrules.unsaved_window(handle, title):
        from . import keep
        verdict, line = keep.before_close(handle, title, why)
        if verdict == "stop":
            return res.failed(line, "not_saved", say=line)
        if verdict == "ask" and (refused := confirm.permission(f"Close {title[:60]}? {why}")) is not None:
            return refused
        saved = f"{line} " if verdict == "saved" and line else ""
    if shut(handle):
        actionlog.record(f"closed {title[:40]}", cannot="Open it again yourself.")
        return _say(res.ok, f"{saved}Closed {_short(title)}.", "the window is gone")
    return _say(res.unconfirmed, f"I asked {_short(title)} to close, but it is still open. It may be asking you to save.",
                "still open", "the window")


def _close_every(name, window):
    """"close Notepad" means all of it: each window in turn (asking where work could be lost). WHY: one closed, "Closed Notepad", one left."""
    shut_count, seen = 0, set()
    while window is not None and window[0] not in seen and len(seen) < 10:
        seen.add(window[0])
        done = _close(window)
        if getattr(done, "status", None) != res.OK:  # a refusal comes back as plain words
            return done
        shut_count, window = shut_count + 1, find(name)
        if window is not None and window[0] in seen:  # shut() saw it go; Windows may still list it for a moment
            window = None
    short = done.say.removeprefix("Closed ").rstrip(".")
    if window is not None:
        return _say(res.unconfirmed, f"I closed a {short} window, but another is still open.", "still open", "the window")
    return done if shut_count == 1 else _say(res.ok, f"Closed all {shut_count} {short} windows.", "the windows are gone")


def _alt_tab():
    from . import myrules, localextra
    if why := _blocked() or myrules.never_input(sight.foreground_title()):
        return why
    localextra.send_keys("alt+tab")
    return _say(res.unconfirmed, "Switched window.", "a key press is not read back", "nothing")


def job(t: str):
    """What "t" would do to a window, as a function not yet called. None = not a window command (or no such window)."""
    if re.fullmatch(rf"switch (?:{_THIS})?windows?|switch to {_THIS}(?:other|last|previous) window", t):
        return _alt_tab
    if m := re.fullmatch(rf"switch (?:back |over )?to {_THIS}(.+?)(?: window| app)?", t):
        if len(m.group(1).split()) <= 4 and not m.group(1).endswith(" tab") and (window := find(m.group(1), anywhere=True)):
            return lambda: _switch(window)
        return None
    if m := re.fullmatch(rf"(minimi[sz]e|maximi[sz]e)(?: {_THIS}(?:window|it)| it| this)?", t):
        how = SW_MINIMISE if m.group(1).startswith("mini") else SW_MAXIMISE
        return lambda: _resize(None, how)
    if m := re.fullmatch(rf"(minimi[sz]e|maximi[sz]e) {_THIS}(.+?)(?: window)?", t):
        how = SW_MINIMISE if m.group(1).startswith("mini") else SW_MAXIMISE
        window = find(m.group(2))
        return (lambda: _resize(window, how)) if window else None
    if re.fullmatch(rf"close {_THIS}window", t):
        return lambda: _close(None)
    if m := re.fullmatch(rf"{_ASK}(?:close|shut) (?!down\b){_THIS}(.+?)(?: window)?(?: now| for me)*", t):
        window = find(m.group(1))
        return (lambda: _close_every(m.group(1), window)) if window else None
    return None
