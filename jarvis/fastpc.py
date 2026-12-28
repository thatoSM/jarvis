"""The quick ways to check the screen, done inside our own process (no full-desktop read):
what is under one point (Windows UI Automation), which rectangle the front window is, and whether a window has appeared.
Off Windows and in tests every question answers None, and the old, slower checks are used."""
import sys
import threading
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


def warm_up():
    """Build the Windows UI Automation bindings at start, in the background. WHY: built on first use, one "open" took over 25 s on a busy PC."""
    if sys.platform != "win32" or config.UNDER_TEST or not on():
        return

    def build():
        try:
            import comtypes
            comtypes.CoInitialize()
            ui, automation = _automation()
            _describe(ui, automation.GetFocusedElement())  # WHY: the first real look is paid for here, not by your first words typed
        except Exception as err:
            print(f"(could not prepare the quick screen checks: {type(err).__name__}: {str(err)[:100]})")
        finally:
            _warming.clear()

    _warming.set()
    threading.Thread(target=build, daemon=True).start()


_warming = threading.Event()  # set while the warm-up runs: no action waits for it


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
    if not _ready() or slow() or _warming.is_set():
        return None
    return _within(FIELD_LIMIT, _read_field, x, y)


FIELD_LIMIT = 1.5  # the longest one look at a box may take (on the PC one took 12 s)
SLOW_FOR = 60.0  # after that it is not asked again for this long
_slow_until = float("-inf")


def slow() -> bool:
    return time.monotonic() < _slow_until


def _within(limit, read, *args):
    """read(*args), or None when it has not answered within `limit` seconds. The call is left to finish on its own."""
    global _slow_until
    got = []
    thread = threading.Thread(target=lambda: got.append(read(*args)), daemon=True)
    thread.start()
    thread.join(limit)
    if thread.is_alive():
        _slow_until = time.monotonic() + SLOW_FOR
        print(f"(UI Automation did not answer in {limit:g} s: using the screen picture for {SLOW_FOR:g} s)")
    return got[0] if got else None


def _read_field(x, y):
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


_CELLS = (50029,)  # data item: a spreadsheet cell


def in_document() -> bool:
    """The cursor is in a document that can be edited, or on a spreadsheet cell, whatever the app is called."""
    if not _ready():
        return False
    try:
        import comtypes
        comtypes.CoInitialize()
        ui, automation = _automation()
        element = automation.GetFocusedElement()
        if element.CurrentControlType in _CELLS:
            return _pattern(ui, element, _VALUE, "IUIAutomationValuePattern") is not None
        box = _describe(ui, element)
        return box["kind"] == "document" and box["text"] is not None
    except Exception as err:
        print(f"(could not see what has the cursor: {type(err).__name__}: {str(err)[:100]})")
        return False


def selected():
    """The text selected in the box with the cursor: "" when nothing is, None when Windows cannot say."""
    if not _ready():
        return ""  # off Windows and in tests there is no screen, so nothing of yours is selected
    try:
        import comtypes
        comtypes.CoInitialize()
        ui, automation = _automation()
        element = automation.GetFocusedElement()
        if element.CurrentControlType in _CELLS:  # a chosen cell: typing replaces all of it
            value = _pattern(ui, element, _VALUE, "IUIAutomationValuePattern")
            return (value.CurrentValue or "") if value is not None else None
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


# ---------- the list of one window, without the helper's look at the whole desktop ----------
_KINDS = {50000: "button", 50002: "check box", 50003: "combo box", 50004: "edit", 50005: "hyperlink", 50007: "list item",
          50011: "menu item", 50013: "radio button", 50015: "slider", 50016: "spinner", 50019: "tab item", 50020: "text",
          50024: "tree item", 50029: "data item", 50030: "document", 50031: "split button", 50035: "header item"}
# UI Automation property numbers: rectangle, control type, name, password, has a toggle, toggle state, off screen
_RECT, _TYPE, _NAME, _SECRET, _CAN_TOGGLE, _TOGGLED, _OFFSCREEN = 30001, 30003, 30005, 30019, 30041, 30086, 30022
MAX_ELEMENTS = 500
FEW = 3  # fewer named things than this: a canvas, or a page that has not told Windows about itself yet


def owner_title(hwnd) -> str:
    """The title of the window a dialog belongs to, else ""."""
    if sys.platform != "win32" or not hwnd:
        return ""
    import ctypes
    owner = ctypes.windll.user32.GetWindow(hwnd, 4)  # GW_OWNER
    if not owner:
        return ""
    title = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetWindowTextW(owner, title, 256)
    return title.value


def _popups(main):
    """The app's own dialogs and menus: visible windows of the same program that the window owns, or that have no title."""
    import ctypes
    from ctypes import wintypes
    user32, found = ctypes.windll.user32, []

    def process(hwnd):
        number = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(number))
        return number.value
    mine = process(main)

    def each(hwnd, _):
        if (hwnd != main and user32.IsWindowVisible(hwnd) and process(hwnd) == mine
                and (user32.GetWindow(hwnd, 4) == main or not user32.GetWindowTextLengthW(hwnd))):
            found.append(hwnd)
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return found


def _title(hwnd) -> str:
    import ctypes
    text = ctypes.create_unicode_buffer(256)
    ctypes.windll.user32.GetWindowTextW(hwnd, text, 256)
    return text.value


def element_line(x, y, kind, name, password=False, toggle=None) -> str:
    """One element, written the way the helper writes it, so every check reads both lists alike."""
    extra = (" [password]" if password else "") + ("" if toggle is None else f"  [toggle:{('off', 'on', 'mixed')[toggle]}]")
    return f'({x},{y}) {kind} "{name}"  [action: click]{extra}'


def read_window(match=None):
    """What is in one window and its dialogs: the window in front, or the first whose title passes match().
    None when Windows cannot say enough; then the helper reads the whole screen."""
    if not on() or not _ready():
        return None
    try:
        import comtypes
        comtypes.CoInitialize()
        _ui, automation = _automation()
        main = winfocus.front()
        if match is not None and not match(sight.foreground_title()):
            main = next((h for h, title in winfocus.windows() if match(title)), None)
        if not main:
            return None
        cache = automation.CreateCacheRequest()
        for number in (_RECT, _TYPE, _NAME, _SECRET, _CAN_TOGGLE, _TOGGLED):
            cache.AddProperty(number)
        shown = automation.CreatePropertyCondition(_OFFSCREEN, False)
        lines, count = [], 0
        for hwnd in [main, *_popups(main)]:
            lines.append(f'window "{_title(hwnd) or _title(main)}"')
            found = automation.ElementFromHandle(hwnd).FindAllBuildCache(4, shown, cache)  # 4 = everything inside
            for i in range(found.Length):
                e = found.GetElement(i)
                kind = _KINDS.get(e.CachedControlType)
                name = " ".join((e.CachedName or "").split())
                if not kind or (not name and kind not in ("edit", "combo box", "document")):
                    continue
                box = e.CachedBoundingRectangle
                if box.right <= box.left or box.bottom <= box.top:
                    continue
                toggle = e.GetCachedPropertyValue(_TOGGLED) if e.GetCachedPropertyValue(_CAN_TOGGLE) else None
                lines.append(element_line((box.left + box.right) // 2, (box.top + box.bottom) // 2, kind, name,
                                          bool(e.CachedIsPassword), toggle))
                count += 1
                if count >= MAX_ELEMENTS:
                    break
        return "\n".join(lines) if count >= FEW else None
    except Exception as err:
        print(f"(reading the window failed: {type(err).__name__}: {str(err)[:100]})")
        return None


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
