"""What can go wrong around Jarvis, how he notices, and the ONE sentence he says (see FAILURES.md).

Every message says what happened and what to do, and never claims that the task worked."""
import json
import os
import shutil
import sys
import time
from pathlib import Path

from . import config

MIN_FREE_GB = 2.0
LOCKED = "your screen is locked, so nothing was done; unlock it and ask again"
ELEVATED = "the window in front runs as administrator, so Windows blocks my clicks and keys there; minimise it and ask again"


def disk_problem(path=None, min_gb=MIN_FREE_GB, usage=shutil.disk_usage):
    try:
        free = usage(str(path or config.ROOT)).free / 1e9
    except OSError:
        return None
    return f"Your disk has only {free:.1f} GB free; empty the Recycle Bin or move some files, or I may stop saving." if free < min_gb else None


def sentence(err):
    """One spoken sentence for an error that brought no sentence of its own."""
    text = f"{type(err).__name__} {err}".lower()
    if "no space left" in text or "disk is full" in text or getattr(err, "errno", None) == 28:
        return "Your disk is full, so I could not finish; free some space and ask again."
    if "database" in text or "sqlite" in text:
        return "My memory file had a problem, so that was not saved; restart Jarvis to repair it."
    if "microphone" in text or "no audio" in text:
        return "I lost the microphone; check that it is plugged in."
    if "out of memory" in text:
        return "The graphics card ran out of memory; close games or other heavy apps and ask again."
    return "Something went wrong and I did not finish; the details are in logs, jarvis dot log."


def screen_locked() -> bool:
    """True on the lock screen (or another secure desktop), where clicks and keys go nowhere."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        user32 = ctypes.windll.user32
        desktop = user32.OpenInputDesktop(0, False, 0x0100)  # DESKTOP_SWITCHDESKTOP
        if not desktop:
            return True
        ok = user32.SwitchDesktop(desktop)
        user32.CloseDesktop(desktop)
        return not ok
    except (OSError, AttributeError):
        return False


def window_is_elevated() -> bool:
    """True when the front window belongs to an administrator program and Jarvis does not (Windows then drops our input)."""
    if sys.platform != "win32":
        return False
    try:
        import ctypes
        from ctypes import wintypes
        if ctypes.windll.shell32.IsUserAnAdmin():
            return False
        k32, adv = ctypes.windll.kernel32, ctypes.windll.advapi32
        k32.OpenProcess.restype = wintypes.HANDLE
        pid = wintypes.DWORD()
        ctypes.windll.user32.GetWindowThreadProcessId(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(pid))
        process = k32.OpenProcess(0x1000, False, pid.value)  # PROCESS_QUERY_LIMITED_INFORMATION
        if not process:
            return False
        token = wintypes.HANDLE()
        try:
            if not adv.OpenProcessToken(wintypes.HANDLE(process), 0x0008, ctypes.byref(token)):
                return ctypes.GetLastError() == 5 or k32.GetLastError() == 5  # access denied: it is above us
            elevated, size = wintypes.DWORD(), wintypes.DWORD()
            adv.GetTokenInformation(token, 20, ctypes.byref(elevated), 4, ctypes.byref(size))  # TokenElevation
            k32.CloseHandle(token)
            return bool(elevated.value)
        finally:
            k32.CloseHandle(wintypes.HANDLE(process))
    except (OSError, AttributeError):
        return False


def write_json(path, data) -> None:
    """Write then rename, so a power cut leaves the old file or the new one, never half of one."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(path.suffix + ".tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1)
        f.flush()
        os.fsync(f.fileno())
    os.replace(tmp, path)


def set_aside(path) -> Path:
    """Rename a damaged file (never delete it: it may be recoverable)."""
    path = Path(path)
    kept = path.with_name(f"{path.name}.damaged-{time.strftime('%Y%m%d-%H%M%S')}")
    os.replace(path, kept)
    return kept
