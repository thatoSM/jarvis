"""Close what the daily 30 opened, and nothing else.

A window is ours only when it did not exist before the run and is one the test opens (Notepad, Calculator, Paint, a folder, or the
browser window the test made for itself). Windows are asked to close (WM_CLOSE), never killed. Anything unclear stays open and is listed."""
import sys
import time

from .pcbench import env

APPS = {"notepad": "open notepad", "calculator": "open calculator", "paint": "open paint", "folder": "open a folder"}


def kind(title, cls):
    if cls == "CabinetWClass":  # a File Explorer folder window (never the taskbar or desktop, which are also explorer.exe)
        return "folder"
    if title.endswith("- Notepad"):
        return "notepad"
    if title.endswith("- Paint"):
        return "paint"
    return "calculator" if title == "Calculator" else None


def _close(hwnd):
    if sys.platform == "win32":
        import ctypes
        ctypes.windll.user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE: the app may still ask to save


class Snapshot:
    """Take one before the run."""

    def __init__(self, windows=env.windows, saved_tabs=env.notepad_saved_tabs, close=_close, wait=time.sleep):
        self._windows, self._close, self._wait = windows, close, wait
        self.before = {h for h, _t, _c in windows()}
        self.old_tabs = bool(saved_tabs())  # text you never saved, which a new Notepad window brings back

    def cleanup(self, opened=(), browser_window=None):
        """opened: the APPS keys the run asked for. Returns (closed, left_open) as lists of plain sentences."""
        self._wait(1.0)
        closed, left, asked, seen = [], [], {}, set()
        for hwnd, title, cls in self._windows():
            if hwnd in self.before:
                continue
            what = kind(title, cls)
            if hwnd == browser_window:
                asked[hwnd] = "the browser window the test made"
            elif what is None or what not in opened:
                left.append(f"{title} (a new window, but not clearly the test's)")
            elif what == "notepad" and (self.old_tabs or title.startswith("*")):
                seen.add(what)
                left.append(f"{title} (it may hold your unsaved text)")
            else:
                seen.add(what)
                asked[hwnd] = title
        for hwnd in asked:
            self._close(hwnd)
        if asked:
            self._wait(1.5)
        still = {h for h, _t, _c in self._windows()}
        for hwnd, title in asked.items():
            (left if hwnd in still else closed).append(title)
        for what in opened:
            if what not in seen:
                left.append(f"{APPS[what]}: no new window appeared, so it may have used one you already had; left alone")
        return closed, left
