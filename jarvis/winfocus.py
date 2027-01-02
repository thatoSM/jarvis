"""Which window is in front, and bringing another one there. Windows only; no keys are ever pressed here."""
import ntpath
import re
import sys
import time

from . import config, sight

# the browser's name ends the window title ("Page - Google Chrome", "Page — Mozilla Firefox")
_BROWSER = re.compile(r"\b(chrome|edge|firefox|brave|opera)\s*$|[-—]\s*(google )?(chrome|brave|opera)\b", re.I)


def is_browser(title) -> bool:
    return bool(_BROWSER.search(title or ""))


def windows():
    """(handle, title) of every visible window with a title, front to back. Empty off Windows."""
    if sys.platform != "win32":
        return []
    import ctypes
    from ctypes import wintypes
    user32, out = ctypes.windll.user32, []

    def each(hwnd, _):
        buf = ctypes.create_unicode_buffer(256)
        user32.GetWindowTextW(hwnd, buf, 256)
        if buf.value and user32.IsWindowVisible(hwnd):
            out.append((hwnd, buf.value))
        return True
    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return out


def on_screen():
    """(title, (left, top, right, bottom), hides what is under it) of every window that is not minimised, front to back."""
    if sys.platform != "win32":
        return []
    import ctypes
    import os
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    dwm = ctypes.windll.dwmapi
    left, top, width, height = (user32.GetSystemMetrics(n) for n in (76, 77, 78, 79))  # all monitors together
    out = []
    for hwnd, title in windows():
        cloaked, box, pid = wintypes.DWORD(), wintypes.RECT(), wintypes.DWORD()
        dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(cloaked), ctypes.sizeof(cloaked))
        if user32.IsIconic(hwnd) or cloaked.value:  # cloaked = on another virtual desktop
            continue
        # the real edges: GetWindowRect adds invisible borders, which would seem to hide more than they do
        if dwm.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(box), ctypes.sizeof(box)):
            user32.GetWindowRect(hwnd, ctypes.byref(box))
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        see_through = user32.GetWindowLongW(hwnd, -20) & (0x80000 | 0x20)  # layered or click-through, like our own overlay
        rect = (max(box.left, left), max(box.top, top), min(box.right, left + width), min(box.bottom, top + height))
        out.append((title, rect, not see_through and pid.value != os.getpid()))
    return out


def frame(hwnd):
    """(left, top, right, bottom) as seen, or None when it is minimised or cannot be read."""
    if sys.platform != "win32":
        return None
    import ctypes
    from ctypes import wintypes
    user32, box = ctypes.windll.user32, wintypes.RECT()
    if user32.IsIconic(wintypes.HWND(hwnd)):
        return None
    if ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 9, ctypes.byref(box), ctypes.sizeof(box)):
        if not user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(box)):
            return None
    return (box.left, box.top, box.right, box.bottom)


def beside(left_hwnd, right_hwnd) -> bool:
    """Put one window on the left half and one on the right half of the screen the first is on (the taskbar stays free)."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class Info(ctypes.Structure):
        _fields_ = [("size", wintypes.DWORD), ("screen", wintypes.RECT), ("work", wintypes.RECT), ("flags", wintypes.DWORD)]
    user32 = ctypes.windll.user32
    user32.MonitorFromWindow.restype = wintypes.HANDLE
    info = Info(size=ctypes.sizeof(Info))
    if not user32.GetMonitorInfoW(wintypes.HANDLE(user32.MonitorFromWindow(wintypes.HWND(left_hwnd), 2)), ctypes.byref(info)):
        return False
    area, middle = info.work, (info.work.left + info.work.right) // 2
    for hwnd, x, end in ((left_hwnd, area.left, middle), (right_hwnd, middle, area.right)):
        user32.ShowWindow(wintypes.HWND(hwnd), 9)  # a maximised or minimised window cannot be placed
        seen, real = frame(hwnd), wintypes.RECT()
        user32.GetWindowRect(wintypes.HWND(hwnd), ctypes.byref(real))
        # WHY: Windows 10 has invisible borders, so the asked-for size is not the seen size
        edge = (seen[0] - real.left, real.right - seen[2], real.bottom - seen[3]) if seen else (0, 0, 0)
        user32.SetWindowPos(wintypes.HWND(hwnd), wintypes.HWND(0), x - edge[0], area.top, end - x + edge[0] + edge[1],
                            area.bottom - area.top + edge[2], 0x0040)  # show, and on top of the others
    return True


def _raise(hwnd):
    import ctypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    if user32.IsIconic(hwnd):
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
    # WHY attach: Windows only lets the thread that owns the front window hand the focus over
    mine = kernel32.GetCurrentThreadId()
    front = user32.GetWindowThreadProcessId(user32.GetForegroundWindow(), None)
    user32.AttachThreadInput(mine, front, True)
    user32.SetForegroundWindow(hwnd)
    user32.BringWindowToTop(hwnd)
    user32.AttachThreadInput(mine, front, False)


# title words that name no particular window
_DULL = {"the", "and", "for", "you", "new", "tab", "home", "google", "microsoft", "edge", "personal", "page", "pages", "more", "client", "screen"}


def _stays_behind(title) -> bool:
    """While a game is in front, bringing another window forward takes you out of it: that counts as input. Only for a window
    you named, or for tabs and pages when you asked for one to be shown."""
    from . import checkpoint, confirm, games
    if not games.input_refusal():
        return False
    words = (confirm.current().words or "").lower()
    if any(re.search(rf"\b{re.escape(w)}\b", words) for w in re.findall(r"[a-z0-9]{3,}", (title or "").lower()) if w not in _DULL):
        return False
    return not (checkpoint.asks_to_do(words) and is_browser(title or "") and re.search(r"\b(?:tab|page|website|site|video|browser)\b", words))


def cloaked(hwnd) -> bool:
    """Listed as visible and not there to see: a sleeping Settings app, or a window on another virtual desktop."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    value = wintypes.DWORD()
    ctypes.windll.dwmapi.DwmGetWindowAttribute(wintypes.HWND(hwnd), 14, ctypes.byref(value), ctypes.sizeof(value))
    return bool(value.value)


def texts(hwnd) -> list:
    """The words written in a plain Windows box (what "Are you sure?" says). Empty for programs that draw their own."""
    if sys.platform != "win32" or not hwnd:
        return []
    import ctypes
    from ctypes import wintypes
    user32, out = ctypes.windll.user32, []

    def each(child, _):
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(child, buf, 512)
        if buf.value and user32.IsWindowVisible(child):
            out.append(buf.value)
        return len(out) < 40
    user32.EnumChildWindows(wintypes.HWND(hwnd), ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return out


def stays_behind(title) -> bool:
    return _stays_behind(title)


def focus(match, wait=0.3) -> bool:
    """Make a window whose title passes match() the front one. True only when Windows really shows it in front."""
    if match(sight.foreground_title()):
        return True
    for hwnd, title in windows():
        if match(title):
            if _stays_behind(title):
                return False
            try:
                _raise(hwnd)
            except Exception:
                return False
            time.sleep(wait)
            return bool(match(sight.foreground_title()))
    return False


def front():
    """Handle of the window in front (None off Windows)."""
    if sys.platform != "win32":
        return None
    import ctypes
    return ctypes.windll.user32.GetForegroundWindow()


def exists(hwnd) -> bool:
    """Is that window still there to be seen? (A closed or hidden one is not.)"""
    if sys.platform != "win32":
        return False
    import ctypes
    return bool(ctypes.windll.user32.IsWindowVisible(hwnd))


def raise_window(hwnd, wait=0.3) -> bool:
    if hwnd is None:
        return False
    if front() != hwnd:
        if _stays_behind(next((t for h, t in windows() if h == hwnd), "")):
            return False
        try:
            _raise(hwnd)
        except Exception:
            return False
        time.sleep(wait)
    return front() == hwnd


def _program(hwnd):
    """(process id, "name.exe") that owns a window, or None."""
    import ctypes
    from ctypes import wintypes
    user32, kernel32 = ctypes.windll.user32, ctypes.windll.kernel32
    pid = wintypes.DWORD()
    user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(pid))
    kernel32.OpenProcess.restype = wintypes.HANDLE
    process = kernel32.OpenProcess(0x1000, False, pid.value)  # QUERY_LIMITED_INFORMATION: also allowed for games run as admin
    if not process:
        return None
    try:
        path, size = ctypes.create_unicode_buffer(1024), wintypes.DWORD(1024)
        if not kernel32.QueryFullProcessImageNameW(wintypes.HANDLE(process), 0, path, ctypes.byref(size)):
            return None
        return pid.value, ntpath.basename(path.value).lower()
    finally:
        kernel32.CloseHandle(wintypes.HANDLE(process))


def front_program():
    """(process id, "name.exe") of the window in front. None off Windows or when it cannot be read."""
    # WHY not under test: a test's pretend game must not be remembered as a real program that is still open
    if sys.platform != "win32" or config.UNDER_TEST:
        return None
    hwnd = front()
    return _program(hwnd) if hwnd else None


def has_window(pid, name) -> bool:
    """Does that program still have a window on screen or minimised? (The name guards against a reused process id.)"""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes
    user32, found = ctypes.windll.user32, []

    def each(hwnd, _):
        owner = wintypes.DWORD()
        user32.GetWindowThreadProcessId(wintypes.HWND(hwnd), ctypes.byref(owner))
        if owner.value == pid and user32.IsWindowVisible(wintypes.HWND(hwnd)) and _program(hwnd) == (pid, name):
            found.append(hwnd)
        return not found
    user32.EnumWindows(ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)(each), 0)
    return bool(found)
