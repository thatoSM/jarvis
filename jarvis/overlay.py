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
import sys
import threading

from . import config, look, tkhost, winhide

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
    """True when a real overlay is drawing."""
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
    """One full-screen, see-through, click-through tkinter window. Needs a Windows desktop. Lives in the shared tk thread
    (jarvis/tkhost.py) and is only hidden, never destroyed."""

    def __init__(self):
        self.excluded_from_capture = None  # set by the tk thread: did Windows accept the capture exclusion?
        self._win = self._canvas = None  # only touched inside the tk thread
        self._timer = None
        self._size = (0, 0)
        self._used = False
        tkhost.on_shutdown(self._drop)

    def _drop(self):
        self._win = self._canvas = self._timer = None

    def draw(self, x, y, label, hold):
        self._send(lambda root: self._draw(root, x, y, label, hold))

    def banner(self, label, hold):
        self._send(lambda root: self._banner(root, label, hold))

    def clear(self):
        if self._used:
            tkhost.post(lambda root: self._canvas is not None and self._wipe())

    def close(self):
        if self._used:
            tkhost.post(lambda root: self._win is not None and (self._wipe(), self._win.withdraw()))

    def _send(self, fn):
        self._used = True
        tkhost.post(fn)

    def _ensure(self, root):
        import tkinter as tk
        if self._win is None:
            win = tkhost.toplevel(root)
            win.title("Jarvis overlay")
            win.overrideredirect(True)
            win.attributes("-topmost", True)
            win.configure(bg=TRANSPARENT)
            win.attributes("-transparentcolor", TRANSPARENT)
            w, h = win.winfo_screenwidth(), win.winfo_screenheight()
            win.geometry(f"{w}x{h}+0+0")
            self._canvas = tk.Canvas(win, width=w, height=h, bg=TRANSPARENT, highlightthickness=0, bd=0)
            self._canvas.pack()
            win.deiconify()
            win.update()
            self._harden(win)
            winhide.leave_out_of_pictures(win)
            self._win, self._size = win, (w, h)
        else:
            self._win.deiconify()

    def _wipe(self):
        self._canvas.delete("all")

    def _show_for(self, root, hold):
        if self._timer is not None:
            try:
                root.after_cancel(self._timer)
            except Exception:
                pass
        self._timer = root.after(int(max(0.2, hold) * 1000), self._wipe) if hold else None

    def _text_box(self, label, x, y):
        canvas = self._canvas
        t = canvas.create_text(x, y, text=label, anchor="nw", font=("Segoe UI", 13, "bold") if look.classic() else ("Segoe UI", 11), fill="white" if look.classic() else look.TEXT)
        bx = canvas.bbox(t)
        r = canvas.create_rectangle(bx[0] - 8, bx[1] - 4, bx[2] + 8, bx[3] + 4, fill="#0b5fff" if look.classic() else look.BACKGROUND,
                                    outline="white" if look.classic() else look.BORDER, width=2)
        canvas.tag_raise(t, r)

    def _draw(self, root, x, y, label, hold):
        self._ensure(root)
        self._wipe()
        canvas, (w, h) = self._canvas, self._size
        marker = "#ff2d55" if look.classic() else look.NEEDS_YES if look.now.waiting else look.NORMAL
        canvas.create_oval(x - RING, y - RING, x + RING, y + RING, outline=marker, width=5)
        canvas.create_oval(x - 4, y - 4, x + 4, y + 4, fill=marker, outline="")
        lx = min(max(8, x + RING + 10), w - 360)
        self._text_box(label, lx, max(8, y - 14))
        self._show_for(root, hold)

    def _banner(self, root, label, hold):
        self._ensure(root)
        self._wipe()
        w = self._size[0]
        self._text_box(label, max(8, w // 2 - 160), 40)
        self._show_for(root, hold)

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
