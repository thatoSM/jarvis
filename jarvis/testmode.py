r"""Runs one test mode and leaves nothing open afterwards:  python -m jarvis.testmode pcbench --runs 1

One rule for every test, instead of clean-up code in each: Windows puts this program and everything it starts in one "job"
and ends them all together, also after Ctrl+C, a crash or a closed PowerShell window. New windows
are asked to close first, so one that wants to save your text stays open and is named. A window that was there before is never touched."""
import os
import runpy
import subprocess
import sys

from .winproc import NO_WINDOW

BREAKAWAY = 0x01000000  # CREATE_BREAKAWAY_FROM_JOB
KILL_ON_CLOSE, BREAKAWAY_OK = 0x2000, 0x0800  # the job's limits
_job = None  # (kernel32, the job, set its limits); the handle must stay open for as long as this program runs


def end_together() -> bool:
    """Everything started from here on ends when this program ends."""
    global _job
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class Basic(ctypes.Structure):
        _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64), ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t), ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD), ("Affinity", ctypes.c_size_t), ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD)]

    class Extended(ctypes.Structure):
        _fields_ = [("Basic", Basic), ("IoInfo", ctypes.c_uint64 * 6), ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t), ("PeakProcessMemoryUsed", ctypes.c_size_t), ("PeakJobMemoryUsed", ctypes.c_size_t)]
    k32 = ctypes.WinDLL("kernel32", use_last_error=True)
    k32.CreateJobObjectW.restype = k32.GetCurrentProcess.restype = wintypes.HANDLE
    k32.SetInformationJobObject.argtypes = [wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD]
    k32.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
    k32.IsProcessInJob.argtypes = [wintypes.HANDLE, wintypes.HANDLE, ctypes.POINTER(wintypes.BOOL)]
    k32.OpenProcess.restype = wintypes.HANDLE
    k32.CloseHandle.argtypes = [wintypes.HANDLE]

    def limit(flags):
        limits = Extended()
        limits.Basic.LimitFlags = flags
        return k32.SetInformationJobObject(job, 9, ctypes.byref(limits), ctypes.sizeof(limits))
    job = k32.CreateJobObjectW(None, None)
    if not (job and limit(KILL_ON_CLOSE | BREAKAWAY_OK) and k32.AssignProcessToJobObject(job, k32.GetCurrentProcess())):
        print(f"(Windows refused the clean-up job, error {ctypes.get_last_error()}: close what the test leaves open yourself.)")
        return False
    _job = (k32, job, limit)
    return True


def started_here(pid) -> bool:
    """Was this program started by the test (by us, or by something we started)?"""
    if _job is None:
        return False
    import ctypes
    k32, job, _limit = _job
    inside = ctypes.c_int(0)
    process = k32.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not process:
        return False
    k32.IsProcessInJob(process, job, ctypes.byref(inside))
    k32.CloseHandle(process)
    return bool(inside.value)


def window_pid(hwnd) -> int:
    import ctypes
    pid = ctypes.c_ulong(0)
    ctypes.windll.user32.GetWindowThreadProcessId(hwnd, ctypes.byref(pid))
    return pid.value


def spare(pids) -> None:
    """These programs still ask about unsaved text: end all the others now, and let these live on after us."""
    import psutil
    ours = [p for p in psutil.process_iter(["name"]) if p.pid != os.getpid() and started_here(p.pid)]
    keep = {p.info["name"] for p in ours if p.pid in pids}  # by name: a browser is many programs
    if not keep:
        return
    for p in ours:
        if p.info["name"] not in keep:
            try:
                p.kill()
            except psutil.Error:
                pass  # already gone
    _job[2](BREAKAWAY_OK)


def start_outside(command, **kw):
    """Start a program that must live on after the test (the background Jarvis)."""
    flags = kw.pop("creationflags", 0) | NO_WINDOW
    try:
        return subprocess.Popen(command, creationflags=flags | (BREAKAWAY if os.name == "nt" else 0), **kw)
    except OSError:  # some outer job of Windows does not allow leaving it
        return subprocess.Popen(command, creationflags=flags, **kw)


def main(argv=None) -> int:
    name, *args = sys.argv[1:] if argv is None else argv
    from . import testcleanup
    end_together()
    before = testcleanup.Snapshot(ours=lambda hwnd: started_here(window_pid(hwnd)))
    sys.argv = [name, *args]
    try:
        runpy.run_module(f"jarvis.{name}" if name != "jarvis" else "jarvis", run_name="__main__", alter_sys=True)
        return 0
    except SystemExit as end:
        if isinstance(end.code, str):  # sys.exit("why"): Python itself would print it
            print(end.code)
        return end.code if isinstance(end.code, int) else int(end.code is not None)
    except KeyboardInterrupt:
        print("Stopped.")
        return 1
    finally:
        closed, left = before.cleanup(None)
        if closed:
            print("Closed: " + "; ".join(closed))
        if left:
            print("Still open: " + "; ".join(left))
            if _job:
                spare({window_pid(h) for h, _t, _c in before.new()})


if __name__ == "__main__":
    sys.exit(main())
