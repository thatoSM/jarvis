"""ONE tkinter thread for everything Jarvis draws (the "can see your screen" sign, the overlay ring, the caption bar).

WHY: tkinter objects must be created, used and freed by ONE thread. Three threads that each made and destroyed their own Tk()
root crashed Jarvis on the second screen question ("Tcl_AsyncDelete: async handler deleted by the wrong thread", exit 2147483651).
Now a single hidden root lives for the whole run, every window is a Toplevel that is only hidden and shown (never destroyed),
and the only cleanup (at exit) happens inside this same thread."""
import atexit
import gc
import os
import queue
import sys
import threading

_q = queue.Queue()
_thread = None
_root = None
_error = None
_ready = threading.Event()
_lock = threading.Lock()
_closing = False
_hooks = []


class _Job:
    def __init__(self, fn):
        self.fn, self.result, self.error, self.done = fn, None, None, threading.Event()


def start(timeout=5.0) -> bool:
    """Make sure the tk thread is up. False (see error()) when there is no desktop or no tkinter."""
    global _thread, _error
    with _lock:
        if _closing:
            return False
        if _thread is None or not _thread.is_alive():
            _error = None
            _ready.clear()
            _thread = threading.Thread(target=_loop, daemon=True, name="tk-host")
            _thread.start()
    _ready.wait(timeout)
    return _root is not None and _error is None


def error():
    return _error


def run(fn, wait=True, timeout=5.0):
    """Run fn(root) in the tk thread. With wait=True the result is returned (an exception in fn is raised here)."""
    if not start(timeout):
        raise RuntimeError(f"no tkinter window possible: {_error}")
    job = _Job(fn)
    _q.put(job)
    if not wait:
        return None
    if not job.done.wait(timeout):
        raise TimeoutError("the tk thread did not answer")
    if job.error is not None:
        raise job.error
    return job.result


def post(fn):
    """Fire and forget: run fn(root) in the tk thread; never raises, never blocks (a missing desktop is simply skipped)."""
    try:
        run(fn, wait=False, timeout=1.0)
    except Exception:
        pass


def _loop():
    global _root, _error
    try:
        import tkinter as tk
        try:
            import ctypes
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # WHY: pixel numbers from Windows-MCP are real pixels, not scaled ones
        except Exception:
            pass
        root = tk.Tk()
        root.withdraw()
    except Exception as err:
        _error = err
        _ready.set()
        return
    _root = root

    def pump():
        try:
            while True:
                job = _q.get_nowait()
                try:
                    job.result = job.fn(root)
                except Exception as err:
                    job.error = err
                job.done.set()
        except queue.Empty:
            pass
        if not _closing_requested.is_set():
            root.after(15, pump)
        else:
            root.quit()

    _ready.set()
    pump()
    try:
        root.mainloop()
    finally:
        for hook in list(_hooks):  # every owner lets go of its widgets here, in this thread: the last reference to the Tcl
            try:                   # interpreter must not be dropped by the main thread (that is the Tcl_AsyncDelete crash)
                hook()
            except Exception:
                pass
        try:
            root.destroy()
        except Exception:
            pass
        del root
        _root = None
        gc.collect()  # freed here, by the thread that made it


_closing_requested = threading.Event()


def shutdown(timeout=3.0):
    """At exit: stop the loop and let the tk thread free everything itself."""
    global _closing
    _closing = True
    _closing_requested.set()
    t = _thread
    if t is not None and t.is_alive() and t is not threading.current_thread():
        t.join(timeout)


atexit.register(shutdown)


def toplevel(root, **kw):
    """A new hidden window (call inside the tk thread)."""
    import tkinter as tk
    win = tk.Toplevel(root, **kw)
    win.withdraw()
    return win


def on_shutdown(hook):
    """Register hook() to run in the tk thread at exit, before the root is destroyed. Owners of widgets set them to None there."""
    _hooks.append(hook)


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
