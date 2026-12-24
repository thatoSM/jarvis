"""The quick ways to check the screen, done inside our own process (no full-desktop read):
what is under one point (Windows UI Automation), which rectangle the front window is, and whether a window has appeared.
Off Windows and in tests every question answers None, and the old, slower checks are used."""
import sys
import time

from . import config, winfocus

WINDOW_POLL = 0.05
_uia = None


def on() -> bool:
    return config.PC_FAST


def _automation():
    global _uia
    if _uia is None:
        import comtypes.client
        comtypes.client.GetModule("UIAutomationCore.dll")
        from comtypes.gen import UIAutomationClient as ui
        _uia = (ui, comtypes.client.CreateObject(ui.CUIAutomation, interface=ui.IUIAutomation))
    return _uia


def names_at(x: int, y: int):
    """The names of the thing at x, y and of up to three things it sits in. None when Windows could not say."""
    if sys.platform != "win32" or config.UNDER_TEST:
        return None
    try:
        import comtypes
        from ctypes.wintypes import POINT
        comtypes.CoInitialize()  # tools run on their own threads
        ui, automation = _automation()
        element = automation.ElementFromPoint(POINT(int(x), int(y)))
        walker, names = automation.ControlViewWalker, []
        for _ in range(4):
            if not element:
                break
            names.append(element.CurrentName or "")
            element = walker.GetParentElement(element)
        return names
    except Exception as err:
        print(f"(quick check of the click point failed: {type(err).__name__}: {str(err)[:100]})")
        return None


def still_there(name: str, x: int, y: int) -> bool:
    """True only when Windows names the same thing at that point. Any doubt is False: then the whole screen is read."""
    def plain(text):
        return " ".join((text or "").split()).casefold()
    wanted = plain(name)
    return bool(wanted) and wanted in [plain(n) for n in (names_at(x, y) or [])]


def front_box():
    """(left, top, right, bottom) of the window in front, or None."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    rect = wintypes.RECT()
    if not ctypes.windll.user32.GetWindowRect(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(rect)):
        return None
    if rect.right - rect.left < 50 or rect.bottom - rect.top < 50:
        return None
    return rect.left, rect.top, rect.right, rect.bottom


def wait_for_window(wanted: str, seconds: float, windows=None, focus=None, clock=time.monotonic, sleep=time.sleep):
    """Look every 50 ms for a window whose title holds `wanted`; bring it to the front the moment it exists.
    Returns its title, or None when no such window appeared in `seconds`. Another window staying in front is not a failure."""
    low, windows, focus = wanted.casefold(), windows or winfocus.windows, focus or winfocus.focus
    end, seen = clock() + seconds, None
    while True:
        for _hwnd, title in windows():
            if low in title.casefold():
                if focus(lambda t: low in (t or "").casefold()):
                    return title
                seen = seen or (title, clock())
        if seen and clock() >= min(seen[1] + 1.0, end):  # it is there and Windows will not raise it: say so
            return seen[0]
        if clock() >= end:
            return None
        sleep(WINDOW_POLL)
