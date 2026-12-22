"""Hides the black console window that the PC-control helper (Windows-MCP) can open on Windows.

The mcp library already starts the helper with CREATE_NO_WINDOW, but a console can still appear when `uv` or Windows-MCP starts
their own child processes. So for the first seconds after the helper starts we also hide any CONSOLE window that belongs to the
helper's own process tree. Only console windows are touched (never a browser or an app you asked for), and only the helper's tree.
Not testable on Linux except for the pure parts; the Windows calls are untested until the owner's PC runs it."""
import os
import threading
import time

CONSOLE_CLASSES = ("ConsoleWindowClass", "PseudoConsoleWindow", "CASCADIA_HOSTING_WINDOW_CLASS")
HIDE_SECONDS = 30.0  # how long after a (re)start we keep looking
POLL_SECONDS = 0.3


def descendants(parent_of, root):
    """All pids below `root` in a {pid: parent pid} map (root itself included). Safe against loops."""
    found, todo = {root}, [root]
    while todo:
        current = todo.pop()
        for pid, parent in parent_of.items():
            if parent == current and pid not in found:
                found.add(pid)
                todo.append(pid)
    return found


def hide_loop(get_parents, get_windows, hide, root, seconds=HIDE_SECONDS, poll=POLL_SECONDS, sleep=time.sleep, clock=time.monotonic, stop=lambda: False):
    """Poll for `seconds`; hide console windows owned by the tree under `root`. Returns how many windows were hidden.
    get_parents() -> {pid: ppid}; get_windows() -> [(hwnd, owner pid, class name, visible)]; hide(hwnd)."""
    end, hidden, done = clock() + seconds, 0, set()
    while clock() < end and not stop():
        try:
            tree = descendants(get_parents(), root)
            for hwnd, pid, cls, visible in get_windows():
                if visible and pid in tree and pid != os.getpid() and cls in CONSOLE_CLASSES and hwnd not in done:
                    hide(hwnd)
                    done.add(hwnd)
                    hidden += 1
        except Exception:  # a hiding problem must never break PC control
            pass
        sleep(poll)
    return hidden


# ---------- the real Windows calls (only used when os.name == "nt") ----------
def _win_parents():
    import ctypes
    from ctypes import wintypes

    class ENTRY(ctypes.Structure):
        _fields_ = [("dwSize", wintypes.DWORD), ("cntUsage", wintypes.DWORD), ("th32ProcessID", wintypes.DWORD),
                    ("th32DefaultHeapID", ctypes.c_size_t), ("th32ModuleID", wintypes.DWORD), ("cntThreads", wintypes.DWORD),
                    ("th32ParentProcessID", wintypes.DWORD), ("pcPriClassBase", ctypes.c_long), ("dwFlags", wintypes.DWORD),
                    ("szExeFile", ctypes.c_wchar * 260)]

    k32 = ctypes.windll.kernel32
    k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
    snap = k32.CreateToolhelp32Snapshot(2, 0)  # 2 = TH32CS_SNAPPROCESS
    parents = {}
    try:
        entry = ENTRY()
        entry.dwSize = ctypes.sizeof(ENTRY)
        ok = k32.Process32FirstW(snap, ctypes.byref(entry))
        while ok:
            parents[entry.th32ProcessID] = entry.th32ParentProcessID
            ok = k32.Process32NextW(snap, ctypes.byref(entry))
    finally:
        k32.CloseHandle(snap)
    return parents


def _win_windows():
    import ctypes
    from ctypes import wintypes
    user32 = ctypes.windll.user32
    out = []

    @ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
    def each(hwnd, _):
        pid = wintypes.DWORD()
        user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
        name = ctypes.create_unicode_buffer(256)
        user32.GetClassNameW(hwnd, name, 256)
        out.append((hwnd, pid.value, name.value, bool(user32.IsWindowVisible(hwnd))))
        return True

    user32.EnumWindows(each, 0)
    return out


def _win_hide(hwnd):
    import ctypes
    ctypes.windll.user32.ShowWindow(hwnd, 0)  # 0 = SW_HIDE


def leave_out_of_pictures(widget) -> None:
    """Jarvis's own tk window stays on your screen but is left out of screenshots, so it never covers what Gemini reads."""
    if os.name != "nt":
        return
    try:
        import ctypes
        from ctypes import wintypes
        user32 = ctypes.windll.user32
        user32.GetAncestor.argtypes, user32.GetAncestor.restype = [wintypes.HWND, wintypes.UINT], wintypes.HWND
        user32.SetWindowDisplayAffinity.argtypes = [wintypes.HWND, wintypes.DWORD]
        user32.SetWindowDisplayAffinity(user32.GetAncestor(widget.winfo_id(), 2), 0x11)  # GA_ROOT, WDA_EXCLUDEFROMCAPTURE
    except Exception as err:
        print(f"(could not leave a window out of screenshots: {err})")


def hide_helper_console(root_pid=None):
    """Start the hider for the helper tree under `root_pid` (default: this process, because the helper is our child).
    Does nothing off Windows. Returns the thread (or None)."""
    if os.name != "nt":
        return None
    root = root_pid or os.getpid()
    thread = threading.Thread(target=hide_loop, args=(_win_parents, _win_windows, _win_hide, root), name="hide-helper-console", daemon=True)
    thread.start()
    return thread
