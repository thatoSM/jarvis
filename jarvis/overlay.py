"""Screen overlay: a see-through layer on top of your screen that rings the next thing Jarvis will click or type into, and says
what step he is on ("Step 3: click 'Search'"). Plus "show me how": a mode where he only POINTS and you do the clicking.

Rules, all decided in code:
  * the overlay never takes focus and never takes a click: the window is click-through (WS_EX_TRANSPARENT) and no-activate
  * it asks Windows to leave it out of screen captures (SetWindowDisplayAffinity), so the pictures that go to Gemini do not contain it.
    If Windows refuses (older than Windows 10 2004), it says so once and the ring may be in the pictures
  * OVERLAY=0 in .env turns it off completely: the pc_* tools work exactly as before
  * in show-me mode no click, key, typing or scroll is ever sent: pc.py's single _call() point turns them into pointing
  * an overlay that cannot start (no desktop, no tkinter) is silently skipped: it must never stop a task
Drawing is behind a tiny backend (draw / banner / clear / close) so the tests can fake it."""
import queue
import sys
import threading

from . import config

TRANSPARENT = "#010101"  # this exact colour is see-through and click-through
RING = 34  # ring radius in pixels

_backend = None
_backend_tried = False
_lock = threading.Lock()
_steps = 0
_show_me = False
history = []  # (what, label) of everything shown, for the tests and the log


def enabled() -> bool:
    return bool(config.OVERLAY)


def visible() -> bool:
    """True when a real overlay is drawing (the short 'see it first' pause is skipped otherwise)."""
    return _backend is not None or not _backend_tried and sys.platform == "win32"


def show_me_on() -> bool:
    return _show_me


def set_show_me(on: bool) -> None:
    global _show_me
    _show_me = bool(on)
    if _show_me:
        banner("Show-me mode: I point, you click")
    else:
        clear()


def new_task() -> None:
    """A new request starts: step numbers begin at 1 again."""
    global _steps
    _steps = 0


def next_step() -> int:
    global _steps
    _steps += 1
    return _steps


def set_backend(backend) -> None:
    """Tests (and nothing else) swap in a fake."""
    global _backend, _backend_tried
    _backend, _backend_tried = backend, True


def _get():
    global _backend, _backend_tried
    with _lock:
        if not _backend_tried:
            _backend_tried = True
            _backend = TkOverlay() if sys.platform == "win32" else None  # no desktop overlay elsewhere
        return _backend


def _safe(fn, *args):
    try:
        fn(*args)
    except Exception:
        pass  # drawing must never stop a task


def point(x, y, label, hold=None) -> None:
    """Ring the spot (x, y) and show label next to it for `hold` seconds (config.OVERLAY_HOLD)."""
    if not enabled():
        return
    history.append(("point", label))
    del history[:-200]
    if (b := _get()) is not None:
        _safe(b.draw, int(x), int(y), label, config.OVERLAY_HOLD if hold is None else hold)


def banner(label, hold=None) -> None:
    """Only the step text at the top of the screen (a key press has no spot to ring)."""
    if not enabled():
        return
    history.append(("banner", label))
    del history[:-200]
    if (b := _get()) is not None:
        _safe(b.banner, label, config.OVERLAY_HOLD if hold is None else hold)


def clear() -> None:
    if (b := _backend) is not None:
        _safe(b.clear)


def close() -> None:
    global _backend, _backend_tried
    if _backend is not None:
        _safe(_backend.close)
    _backend, _backend_tried = None, False


def label_for(verb: str, name: str = "", step=None) -> str:
    n = next_step() if step is None else step
    what = f" '{name[:40]}'" if name else ""
    return f"Step {n}: {verb}{what}"


# ---------- the real thing (Windows) ----------
GWL_EXSTYLE = -20
EX_LAYERED, EX_TRANSPARENT, EX_TOOLWINDOW, EX_NOACTIVATE = 0x80000, 0x20, 0x80, 0x08000000
WDA_EXCLUDEFROMCAPTURE = 0x11


class TkOverlay:
    """One full-screen, see-through, click-through tkinter window. Needs a Windows desktop; NOT tested on a real PC yet."""

    def __init__(self):
        self._q = queue.Queue()
        self._thread = None
        self.excluded_from_capture = None  # set by the window thread: did Windows accept the capture exclusion?

    def draw(self, x, y, label, hold):
        self._send(("draw", x, y, label, hold))

    def banner(self, label, hold):
        self._send(("banner", label, hold))

    def clear(self):
        if self._thread is not None:
            self._q.put(("clear",))

    def close(self):
        if self._thread is not None:
            self._q.put(("quit",))

    def _send(self, item):
        self._q.put(item)
        if self._thread is None or not self._thread.is_alive():
            self._thread = threading.Thread(target=self._run, daemon=True, name="overlay")
            self._thread.start()

    def _run(self):
        try:
            import tkinter as tk
            try:
                import ctypes
                ctypes.windll.shcore.SetProcessDpiAwareness(2)  # WHY: pixel numbers from Windows-MCP are real pixels, not scaled ones
            except Exception:
                pass
            root = tk.Tk()
            root.title("Jarvis overlay")
            root.overrideredirect(True)
            root.attributes("-topmost", True)
            root.configure(bg=TRANSPARENT)
            root.attributes("-transparentcolor", TRANSPARENT)
            w, h = root.winfo_screenwidth(), root.winfo_screenheight()
            root.geometry(f"{w}x{h}+0+0")
            canvas = tk.Canvas(root, width=w, height=h, bg=TRANSPARENT, highlightthickness=0, bd=0)
            canvas.pack()
            root.update()
            self._harden(root)
            timer = {"id": None}

            def wipe():
                canvas.delete("all")

            def show_for(hold):
                if timer["id"] is not None:
                    root.after_cancel(timer["id"])
                timer["id"] = root.after(int(max(0.2, hold) * 1000), wipe) if hold else None

            def text_box(label, x, y):
                t = canvas.create_text(x, y, text=label, anchor="nw", font=("Segoe UI", 13, "bold"), fill="white")
                bx = canvas.bbox(t)
                r = canvas.create_rectangle(bx[0] - 8, bx[1] - 4, bx[2] + 8, bx[3] + 4, fill="#0b5fff", outline="white", width=2)
                canvas.tag_raise(t, r)

            def poll():
                try:
                    while True:
                        item = self._q.get_nowait()
                        if item[0] == "quit":
                            root.destroy()
                            return
                        wipe()
                        if item[0] == "draw":
                            _, x, y, label, hold = item
                            canvas.create_oval(x - RING, y - RING, x + RING, y + RING, outline="#ff2d55", width=5)
                            canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill="#ff2d55", outline="")
                            lx = min(max(8, x + RING + 10), w - 360)
                            text_box(label, lx, max(8, y - 14))
                            show_for(hold)
                        elif item[0] == "banner":
                            text_box(item[1], max(8, w // 2 - 160), 40)
                            show_for(item[2])
                except queue.Empty:
                    pass
                root.after(40, poll)
            poll()
            root.mainloop()
        except Exception:
            pass

    def _harden(self, root):
        """Click-through, never active, not in the task bar, and not in screen captures."""
        try:
            import ctypes
            user32 = ctypes.windll.user32
            hwnd = user32.GetAncestor(root.winfo_id(), 2)  # the real top-level window
            style = user32.GetWindowLongW(hwnd, GWL_EXSTYLE)
            user32.SetWindowLongW(hwnd, GWL_EXSTYLE, style | EX_LAYERED | EX_TRANSPARENT | EX_TOOLWINDOW | EX_NOACTIVATE)
            self.excluded_from_capture = bool(user32.SetWindowDisplayAffinity(hwnd, WDA_EXCLUDEFROMCAPTURE))
            if not self.excluded_from_capture:
                print("[overlay] Windows would not hide the overlay from screenshots: the ring may be in the pictures Gemini gets.")
        except Exception:
            self.excluded_from_capture = False
