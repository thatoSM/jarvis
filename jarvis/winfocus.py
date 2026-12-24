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


def focus(match, wait=0.3) -> bool:
    """Make a window whose title passes match() the front one. True only when Windows really shows it in front."""
    if match(sight.foreground_title()):
        return True
    for hwnd, title in windows():
        if match(title):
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


def raise_window(hwnd, wait=0.3) -> bool:
    if hwnd is None:
        return False
    if front() != hwnd:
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
