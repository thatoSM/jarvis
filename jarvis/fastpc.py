"""The quick ways to check the screen, done inside our own process (no full-desktop read):
what is under one point (Windows UI Automation), which rectangle the front window is, and whether a window has appeared.
Off Windows and in tests every question answers None, and the old, slower checks are used."""
import sys
import time

from . import config, sight, winfocus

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


# ---------- what UI Automation says about the box with the cursor and about a click ----------
_FIELD_KINDS = {50003: "combo box", 50004: "edit", 50030: "document"}  # UI Automation control type numbers
_VALUE, _TEXT, _TOGGLE, _SELECT, _EXPAND = 10002, 10014, 10015, 10010, 10005  # UI Automation pattern numbers
MAX_FIELD_TEXT = 20000
FIELD_POLL = 0.03


def _ready() -> bool:
    return sys.platform == "win32" and not config.UNDER_TEST


def _pattern(ui, element, number, interface):
    found = element.GetCurrentPattern(number)
    return found.QueryInterface(getattr(ui, interface)) if found else None


def _describe(ui, element):
    kind = _FIELD_KINDS.get(element.CurrentControlType)
    password = bool(element.CurrentIsPassword)
    box = element.CurrentBoundingRectangle
    text = None
    if kind and not password:  # a password is never read
        value = _pattern(ui, element, _VALUE, "IUIAutomationValuePattern")
        if value is not None:
            if not value.CurrentIsReadOnly:
                text = value.CurrentValue or ""
        elif (words := _pattern(ui, element, _TEXT, "IUIAutomationTextPattern")) is not None:
            text = words.DocumentRange.GetText(MAX_FIELD_TEXT)
    return {"kind": kind, "name": element.CurrentName or "", "password": password, "text": text,
            "rect": (box.left, box.top, box.right, box.bottom)}


def field(x=None, y=None):
    """The box with the cursor, or with x, y the box at that point (nothing is clicked):
    {"kind", "name", "password", "text", "rect"}. text is None when it cannot be read or is read-only.
    None when Windows cannot say. In-process, so it takes milliseconds."""
    if not _ready():
        return None
    try:
        import comtypes
        from ctypes.wintypes import POINT
        comtypes.CoInitialize()
        ui, automation = _automation()
        if x is None:
            return _describe(ui, automation.GetFocusedElement())
        element = automation.ElementFromPoint(POINT(int(x), int(y)))
        for _ in range(3):  # the point can land on the words inside a box
            if element.CurrentControlType in _FIELD_KINDS or element.CurrentIsPassword:
                break
            parent = automation.ControlViewWalker.GetParentElement(element)
            if not parent:
                break
            element = parent
        return _describe(ui, element)
    except Exception as err:
        print(f"(quick check of the text box failed: {type(err).__name__}: {str(err)[:100]})")
        return None


def selected():
    """The text selected in the box with the cursor: "" when nothing is, None when Windows cannot say."""
    if not _ready():
        return ""  # off Windows and in tests there is no screen, so nothing of yours is selected
    try:
        import comtypes
        comtypes.CoInitialize()
        ui, automation = _automation()
        element = automation.GetFocusedElement()
        words = _pattern(ui, element, _TEXT, "IUIAutomationTextPattern")
        if words is None:  # the older Notepad's box has no text pattern: ask the box itself
            return _edit_selected(element.CurrentNativeWindowHandle, element.CurrentClassName)
        ranges = words.GetSelection()
        return "".join(ranges.GetElement(i).GetText(200) for i in range(ranges.Length))
    except Exception as err:
        print(f"(could not check for selected text: {type(err).__name__}: {str(err)[:100]})")
        return None


def _edit_selected(hwnd, kind):
    """The same answer for a plain Windows edit box, which tells where its selection starts and ends."""
    if not hwnd or not str(kind).lower().startswith(("edit", "richedit")):
        return None
    import ctypes
    from ctypes import wintypes
    send = ctypes.WinDLL("user32").SendMessageTimeoutW
    send.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM, wintypes.UINT, wintypes.UINT,
                     ctypes.POINTER(ctypes.c_size_t)]
    answer = ctypes.c_size_t()
    # 0xB0 = EM_GETSEL: start in the low half, end in the high half. A hung window gets 0.5 s.
    if not send(hwnd, 0xB0, 0, 0, 0x0002, 500, ctypes.byref(answer)) or (answer.value & 0xFFFFFFFF) == 0xFFFFFFFF:
        return None
    start, end = answer.value & 0xFFFF, (answer.value >> 16) & 0xFFFF
    return "" if start == end else "selected text"


def inside(box, x: int, y: int) -> bool:
    left, top, right, bottom = box["rect"]
    return left <= x <= right and top <= y <= bottom


def _switches(element):
    """Toggle / selected / expanded state of one element (a checkbox, a tab, a menu)."""
    ui, _automation_object = _automation()
    out = []
    for number, interface, value in ((_TOGGLE, "IUIAutomationTogglePattern", "CurrentToggleState"),
                                     (_SELECT, "IUIAutomationSelectionItemPattern", "CurrentIsSelected"),
                                     (_EXPAND, "IUIAutomationExpandCollapsePattern", "CurrentExpandCollapseState")):
        found = _pattern(ui, element, number, interface)
        out.append(None if found is None else getattr(found, value))
    return tuple(out)


def click_before(x=None, y=None):
    """What to compare with after a click (x, y) or a key press (no point). None when Windows cannot say."""
    if not _ready():
        return None
    try:
        import comtypes
        from ctypes.wintypes import POINT
        comtypes.CoInitialize()
        target = switches = None
        if x is not None:
            _ui, automation = _automation()
            target = automation.ElementFromPoint(POINT(int(x), int(y)))
            switches = _switches(target) if target else None
        return {"front": (winfocus.front(), sight.foreground_title()), "point": None if x is None else (int(x), int(y)),
                "target": target, "switches": switches}
    except Exception as err:
        print(f"(quick check before the step failed: {type(err).__name__}: {str(err)[:100]})")
        return None


def click_seen(before, hung=()) -> str:
    """What UI Automation can PROVE happened since `before`, or "" when it cannot tell."""
    handle, title = winfocus.front(), sight.foreground_title()
    if handle and title and (handle, title) != before["front"] and not any(word in title.lower() for word in hung):
        return "the window in front changed"
    if before["switches"] is not None and any(s is not None for s in before["switches"]):
        try:
            if _switches(before["target"]) != before["switches"]:
                return "the switch or selection changed"
        except Exception:
            return ""  # the element is gone: the slower checks decide
    if before["point"] is not None:
        box = field()
        if box and box["kind"] in ("edit", "combo box") and inside(box, *before["point"]):
            return "the cursor is in that box"
    return ""


def wait_for_click(before, limit: float, hung=(), clock=time.monotonic, sleep=time.sleep) -> str:
    end = clock() + limit
    while True:
        if how := click_seen(before, hung):
            return how
        if clock() >= end:
            return ""
        sleep(FIELD_POLL)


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
