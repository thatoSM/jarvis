"""One look for everything Jarvis shows: a rounded dark bar above the taskbar with an orb, a state label and the subtitles.

    orb: idle = hidden, listening = grey bars follow your mic, thinking = turning ring, speaking = blue bars follow his
         voice, waiting for your yes = steady amber, problem = steady red
    No words for listening, thinking or speaking: motion and colour say it. Text is for what is said, questions and problems.
    an eye and "Can see your screen" whenever he can see the screen. That is never hidden, not even in a full-screen game.

The voice threads only write a few values into `now` (never wait, never draw). The bar's own thread reads them, draws with
Pillow and hands the picture to a click-through Windows window with see-through edges that can never take the keyboard.
LOOK=classic in .env brings back the old subtitle bar and red sign. If this bar cannot start or breaks, the old ones are used."""
import math
import sys
import threading
import time
from dataclasses import dataclass

import numpy as np

from . import config, gpumanager

BACKGROUND, BORDER, TEXT, MINE = "#111A24", "#2B3A4A", "#EEF4FA", "#9FB0C0"
NORMAL, NEEDS_YES, PROBLEM = "#4CC9F0", "#F5B942", "#FF7A70"
LABELS = {"waiting": "Say yes or no", "reconnecting": "Reconnecting"}  # every other state is shown by the orb alone
FADE = 0.10  # seconds to fade in or out
# sizes at 100% display scaling
TEXT_PX, LABEL_PX, ORB, PAD, MAX_SHARE = 14, 11, 32, 14, 0.40


def classic() -> bool:
    return config.LOOK == "classic"


# ---------- what the voice side says (cheap, never blocks) ----------
class Now:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.state = "idle"
        self.mic = 0.0
        self.waiting = False
        self.problem_until, self.problem_text = 0.0, ""
        self.reading = 0  # one-shot screen reads in progress
        self.sight = None  # None, "on" or the reason it is paused
        self._voice = (0.0, 0.05, ())  # start time, seconds per step, loudness steps 0-1
        self.counts = {"steps": 0, "ok": 0, "fail": 0, "stops": 0}  # for the app's reactor (jarvis/hudpanels.py)

    def voice(self, audio, rate):
        """A piece of his speech starts playing now (int16 or float samples)."""
        a = np.asarray(audio, dtype=np.float32).reshape(-1)
        if a.size and np.max(np.abs(a)) > 1.5:
            a = a / 32768.0
        step = max(1, int(rate * 0.05))
        loud = [min(1.0, float(np.sqrt(np.mean(a[i:i + step] ** 2))) * 5) for i in range(0, len(a) - step + 1, step)]
        self._voice = (self.clock(), step / rate, loud)

    def voice_level(self):
        start, step, loud = self._voice
        i = int((self.clock() - start) / step)
        return loud[i] if 0 <= i < len(loud) else 0.0

    def mic_level(self):
        return min(1.0, math.sqrt(max(0.0, self.mic) * 12))  # your mic is quiet: the square root makes soft speech visible

    def problem(self, text, seconds=6.0):
        self.problem_until, self.problem_text = self.clock() + seconds, text


now = Now()


def waiting(on):
    from . import status
    now.waiting = bool(on)
    status.hold("waiting" if on else None)


@dataclass(frozen=True)
class Scene:
    orb: str  # idle (hidden) | listening | thinking | speaking | waiting | problem
    label: str
    eye: str  # "" or the eye's words
    lines: tuple  # ((text, role), ...) per line
    visible: bool


def scene(view, fullscreen=False, state=None):
    """What the bar should show. `view` is the caption model's View."""
    s = state or now
    orb = s.state
    if s.waiting:
        orb = "waiting"
    elif s.clock() < s.problem_until:
        orb = "problem"
    eye = "Can see your screen" if s.sight == "on" or s.reading else f"Screen sight paused: {s.sight}" if s.sight else ""
    lines = tuple(tuple(line) for line in view.lines) if view.alpha > 0 else ()
    if not lines and orb == "problem" and s.problem_text:
        lines = (((s.problem_text[:70], "reply"),),)
    seeing = s.sight == "on" or bool(s.reading)
    visible = bool(seeing or (not fullscreen and (orb != "idle" or lines or eye)))
    return Scene(orb, LABELS.get(orb, ""), eye, lines, visible)


# ---------- drawing (pure Pillow) ----------
def _font(size):
    from PIL import ImageFont
    for name in ("segoeui.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            pass
    return ImageFont.load_default(size=size)


def _rgba(colour, alpha=255):
    return tuple(int(colour[i:i + 2], 16) for i in (1, 3, 5)) + (alpha,)


def _orb_colour(orb):
    return {"waiting": NEEDS_YES, "problem": PROBLEM, "listening": MINE}.get(orb, NORMAL)


class Renderer:
    """Draws the slim bar, as wide as its words (at most 40% of the screen). The panel and text are kept until they change,
    so a moving orb only redraws the small orb square."""

    def __init__(self, scale=1.0, screen_width=1920):
        self.scale = scale
        self.max_width = round(screen_width * MAX_SHARE)
        self.size = (0, 0)
        self.orb_at = (0, 0)
        self._key, self._base = None, None

    def _px(self, value):
        return round(value * self.scale)

    def _fit(self, lines, font, room):
        """The caption's own lines, or (when one is wider than the bar may be) wrapped again: the newest two."""
        if all(font.getlength("".join(t for t, _ in line)) <= room for line in lines):
            return [list(line) for line in lines]
        out, width = [[]], 0.0
        for text, role in (piece for line in lines for piece in line):
            word = text.strip()
            while font.getlength(word) > room:  # one endless word (a web address)
                word = word[:-2] + "\u2026"
            piece = (" " if out[-1] else "") + word
            if out[-1] and width + font.getlength(piece) > room:
                out.append([])
                width, piece = 0.0, word
            out[-1].append((piece, role))
            width += font.getlength(piece)
        return out[-2:]

    def base(self, sc):
        key = (sc.label, sc.eye, sc.lines, sc.orb)
        if key == self._key:
            return self._base
        from PIL import Image, ImageDraw
        px = self._px
        font = _font(px(config.CAPTION_FONT_SIZE if config.CAPTION_FONT_SIZE_SET else TEXT_PX))
        small = _font(px(LABEL_PX))
        left = px(PAD) + (px(ORB + 10) if sc.orb != "idle" else 0)
        room = self.max_width - left - px(PAD)
        lines = self._fit(sc.lines[-2:], font, room)
        eye = px(22) if sc.eye else 0
        label_width = small.getlength(sc.label) + (px(10) if sc.label and sc.eye else 0)
        head_width = label_width + eye + (small.getlength(sc.eye) if sc.eye else 0)
        head = px(LABEL_PX + 5) if sc.label or sc.eye else 0
        ascent, descent = font.getmetrics()
        row = ascent + descent
        text_width = max([head_width] + [font.getlength("".join(t for t, _ in line)) for line in lines])
        w = min(self.max_width, round(left + text_width + px(PAD)) + 1)
        if not text_width:
            w = px(PAD * 2 + ORB)  # only the orb
        h = max(px(ORB + 12), head + row * len(lines) + px(14))
        big = Image.new("RGBA", (w * 2, h * 2), (0, 0, 0, 0))
        ImageDraw.Draw(big).rounded_rectangle([1, 1, w * 2 - 2, h * 2 - 2], radius=px(16) * 2, fill=_rgba(BACKGROUND, 245),
                                              outline=_rgba(BORDER), width=max(2, px(1) * 2))
        img = big.resize((w, h), Image.LANCZOS)
        d = ImageDraw.Draw(img)
        y = (h - head - row * len(lines)) // 2
        d.text((left, y), sc.label, font=small, fill=_rgba(_orb_colour(sc.orb)))
        if sc.eye:
            x = left + label_width
            top, e = y + px(3), px(16)
            d.ellipse([x, top, x + e, top + px(9)], outline=_rgba(TEXT), width=max(1, px(1)))
            d.ellipse([x + e / 2 - px(2), top + px(2), x + e / 2 + px(2), top + px(7)], fill=_rgba(NORMAL))
            d.text((x + eye, y), sc.eye, font=small, fill=_rgba(TEXT))
        for n, line in enumerate(lines):
            x = left
            for text, role in line:
                colour = _rgba(MINE) if role == "heard" else _rgba(MINE, 160) if role == "low" else _rgba(TEXT)
                d.text((x, y + head + row * n), text, font=font, fill=colour)
                x += font.getlength(text)
        self.size, self.orb_at = (w, h), (px(PAD), (h - px(ORB)) // 2)
        self._key, self._base = key, img
        return img

    def orb(self, orb, level, phase):
        from PIL import Image, ImageDraw
        side = self._px(ORB)
        big = Image.new("RGBA", (side * 2, side * 2), (0, 0, 0, 0))
        d = ImageDraw.Draw(big)
        colour, s = _rgba(_orb_colour(orb)), side * 2
        if orb in ("waiting", "problem"):
            d.ellipse([s * 0.18, s * 0.18, s * 0.82, s * 0.82], fill=colour)
        elif orb in ("thinking", "reconnecting"):
            d.arc([s * 0.16, s * 0.16, s * 0.84, s * 0.84], 0, 360, fill=_rgba(BORDER), width=s // 14)
            d.arc([s * 0.16, s * 0.16, s * 0.84, s * 0.84], phase * 360, phase * 360 + 100, fill=colour, width=s // 14)
        elif orb in ("listening", "speaking"):
            for i, weight in enumerate((0.45, 0.75, 1.0, 0.75, 0.45)):
                half = s * (0.06 + 0.34 * min(1.0, level) * weight)
                x = s * (0.14 + 0.16 * i)
                d.rounded_rectangle([x, s / 2 - half, x + s * 0.09, s / 2 + half], radius=s * 0.045, fill=colour)
        return big.resize((side, side), Image.LANCZOS)

    def frame(self, sc, level=0.0, phase=0.0):
        img = self.base(sc).copy()
        if sc.orb != "idle":
            img.alpha_composite(self.orb(sc.orb, level, phase), self.orb_at)
        return img


def premultiplied_bgra(img):
    """The byte layout Windows wants for a see-through window."""
    a = np.asarray(img, dtype=np.uint16)
    out = np.empty(a.shape, dtype=np.uint8)
    alpha = a[..., 3]
    for target, source in ((0, 2), (1, 1), (2, 0)):
        out[..., target] = (a[..., source] * alpha + 127) // 255
    out[..., 3] = alpha
    return out.tobytes()


# ---------- the Windows window ----------
class Window:
    """A click-through, always-on-top, never-focused window showing one picture with see-through edges. Use in one thread only."""

    def __init__(self):
        import ctypes
        from ctypes import wintypes as w
        self.c, self.w = ctypes, w
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(2)  # real pixels, so the bar is sharp when Windows scaling is on
        except Exception:
            pass
        u, g = ctypes.WinDLL("user32"), ctypes.WinDLL("gdi32")
        u.CreateWindowExW.restype = w.HWND
        u.CreateWindowExW.argtypes = [w.DWORD, w.LPCWSTR, w.LPCWSTR, w.DWORD] + [ctypes.c_int] * 4 + [w.HWND, w.HMENU, w.HINSTANCE, w.LPVOID]
        u.GetDC.restype, g.CreateCompatibleDC.restype, g.CreateDIBSection.restype, g.SelectObject.restype = w.HDC, w.HDC, w.HBITMAP, w.HGDIOBJ
        g.CreateCompatibleDC.argtypes, g.SelectObject.argtypes = [w.HDC], [w.HDC, w.HGDIOBJ]
        g.DeleteObject.argtypes = [w.HGDIOBJ]
        g.CreateDIBSection.argtypes = [w.HDC, ctypes.c_void_p, w.UINT, ctypes.POINTER(ctypes.c_void_p), w.HANDLE, w.DWORD]
        u.UpdateLayeredWindow.argtypes = [w.HWND, w.HDC, ctypes.c_void_p, ctypes.c_void_p, w.HDC, ctypes.c_void_p, w.DWORD, ctypes.c_void_p, w.DWORD]
        u.ShowWindow.argtypes = [w.HWND, ctypes.c_int]
        u.SetWindowPos.argtypes = [w.HWND, w.HWND] + [ctypes.c_int] * 4 + [w.UINT]
        u.GetDC.argtypes = [w.HWND]
        u.SetWindowDisplayAffinity.argtypes = [w.HWND, w.DWORD]
        self.u, self.g = u, g
        # layered | transparent to the mouse | not in Alt-Tab | never activated | topmost
        self.hwnd = u.CreateWindowExW(0x80000 | 0x20 | 0x80 | 0x08000000 | 0x8, "STATIC", "Jarvis bar", 0x80000000, 0, 0, 10, 10, None, None, None, None)
        if not self.hwnd:
            raise OSError("Windows would not create the bar window")
        u.SetWindowDisplayAffinity(self.hwnd, 0x11)  # left out of screenshots, so it never covers what Gemini reads
        self.screen = u.GetDC(None)
        self.memory = g.CreateCompatibleDC(self.screen)
        self.bitmap, self.bits, self.size, self.shown = None, ctypes.c_void_p(), None, False

    def pump(self):
        """Answer Windows' messages, or it would call the window "not responding"."""
        msg = self.w.MSG()
        while self.u.PeekMessageW(self.c.byref(msg), None, 0, 0, 1):
            self.u.TranslateMessage(self.c.byref(msg))
            self.u.DispatchMessageW(self.c.byref(msg))

    def scale(self):
        try:
            return self.u.GetDpiForSystem() / 96.0
        except Exception:
            return 1.0

    def _place(self, size):
        area = self.w.RECT()
        self.u.SystemParametersInfoW(0x30, 0, self.c.byref(area), 0)  # the screen without the taskbar
        return area.left + (area.right - area.left - size[0]) // 2, area.bottom - size[1] - 10

    def fullscreen(self):
        """A real full-screen game is in front."""
        return gpumanager.game_running()

    def screen_width(self):
        return self.u.GetSystemMetrics(0)

    def animations(self):
        on = self.w.BOOL(True)
        self.u.SystemParametersInfoW(0x1042, 0, self.c.byref(on), 0)  # Settings > Accessibility > Animation effects
        return bool(on.value)

    def picture(self, size, data):
        c, w = self.c, self.w
        if size != self.size:
            class Header(c.Structure):
                _fields_ = [("biSize", w.DWORD), ("biWidth", w.LONG), ("biHeight", w.LONG), ("biPlanes", w.WORD), ("biBitCount", w.WORD),
                            ("biCompression", w.DWORD), ("biSizeImage", w.DWORD), ("x", w.LONG), ("y", w.LONG), ("used", w.DWORD), ("important", w.DWORD)]
            head = Header(c.sizeof(Header), size[0], -size[1], 1, 32, 0, 0, 0, 0, 0, 0)  # negative height: top row first
            bits = c.c_void_p()
            bitmap = self.g.CreateDIBSection(self.memory, c.byref(head), 0, c.byref(bits), None, 0)
            if not bitmap:
                raise OSError("Windows would not create the bar picture")
            self.g.SelectObject(self.memory, bitmap)
            if self.bitmap:
                self.g.DeleteObject(self.bitmap)
            self.bitmap, self.bits, self.size = bitmap, bits, size
        c.memmove(self.bits, data, len(data))

    def show(self, alpha):
        c, w = self.c, self.w

        class Blend(c.Structure):
            _fields_ = [("op", c.c_ubyte), ("flags", c.c_ubyte), ("alpha", c.c_ubyte), ("format", c.c_ubyte)]
        where, size, origin = w.POINT(*self._place(self.size)), w.SIZE(*self.size), w.POINT(0, 0)
        blend = Blend(0, 0, max(0, min(255, round(alpha * 255))), 1)
        if not self.u.UpdateLayeredWindow(self.hwnd, self.screen, c.byref(where), c.byref(size), self.memory, c.byref(origin), 0, c.byref(blend), 2):
            raise OSError("Windows would not draw the bar")
        if not self.shown:
            self.u.ShowWindow(self.hwnd, 8)  # show without activating
            self.u.SetWindowPos(self.hwnd, w.HWND(-1), 0, 0, 0, 0, 0x13)
            self.shown = True

    def hide(self):
        if self.shown:
            self.u.ShowWindow(self.hwnd, 0)
            self.shown = False


# ---------- the bar ----------
class LookBar:
    """Same start() / close() / error as captions.CaptionBar, so it can stand in for it."""

    def __init__(self, model, enabled=None, log=print, window=None, on_fail=None, clock=time.monotonic):
        from . import captions
        self.model, self.enabled, self.log, self.clock = model, enabled or captions.is_enabled, log, clock
        self._empty = captions.View([], 0.0)
        self.window_factory, self.on_fail = window or Window, on_fail
        self.window = self.renderer = None
        self.error, self.alpha, self._drawn, self._last, self._checked = None, 0.0, None, None, 0.0
        self._fullscreen, self._animate = False, True
        self._closing = threading.Event()

    def start(self, timeout=5.0):
        """The bar gets its own thread. WHY not the tk thread: making tk's hidden root window could take the keyboard focus."""
        if sys.platform != "win32" and self.window_factory is Window:
            self.error = "needs Windows"
            return False
        self._closing.clear()
        ready = threading.Event()
        threading.Thread(target=self._run, args=(ready,), daemon=True, name="look-bar").start()
        if not ready.wait(timeout):
            self.error = "timed out"
            self.close()
        if self.error is not None:
            self.log(f"(New bar not available: {self.error})")
            return False
        return True

    def _run(self, ready):
        """A window belongs to the thread that made it: it is created, drawn and answered to only here."""
        try:
            self.window = self.window_factory()
            self.renderer = Renderer(self.window.scale(), self.window.screen_width())
            self.tick()  # a drawing problem shows now, while the old bar can still take over
        except Exception as err:
            self.error = err
            ready.set()
            return
        ready.set()
        pump = getattr(self.window, "pump", lambda: None)
        try:
            while not self._closing.is_set():
                pump()
                time.sleep(0.04 if self.tick() else 0.06)
            self.window.hide()
        except Exception as err:
            self.log(f"(New bar stopped: {err}. Using the old subtitles.)")
            self.window.hide()
            if self.on_fail:
                self.on_fail()

    def close(self):
        self._closing.set()

    def tick(self):
        """One step, in the bar's thread. True while there is something on screen."""
        t = self.clock()
        if t - self._checked >= 1.0:
            self._checked, self._fullscreen, self._animate = t, self.window.fullscreen(), self.window.animations()
        view = self.model.view() if self.enabled() else self._empty
        sc = scene(view, self._fullscreen)
        dt, self._last = (0.0 if self._last is None else t - self._last), t
        step = dt / FADE if self._animate else 1.0
        self.alpha = min(1.0, self.alpha + step) if sc.visible else max(0.0, self.alpha - step)
        if not sc.visible and self.alpha <= 0:
            self.window.hide()
            self._drawn = None
            return False
        if sc.visible:
            level = now.voice_level() if sc.orb == "speaking" else now.mic_level()
            level, phase = (round(level, 1), round((t % 1.2) / 1.2, 2)) if self._animate else (0.5, 0.0)
            moving = (level if sc.orb in ("listening", "speaking") else 0.0, phase if sc.orb in ("thinking", "reconnecting") else 0.0)
            if (sc, moving) != self._drawn:
                frame = self.renderer.frame(sc, level, phase)  # first: it sets the size for these words
                self.window.picture(frame.size, premultiplied_bgra(frame))
                self._drawn = (sc, moving)
        if self._drawn is not None:
            self.window.show(self.alpha)
        return True


_bar = None  # the one bar of this program


def open_bar(model, log=print, on_fail=None):
    """The new bar showing `model`, or None (LOOK=classic, or it cannot start: the caller uses the old one)."""
    global _bar
    if classic():
        return None
    bar = LookBar(model, log=log, on_fail=on_fail)
    if not bar.start():
        return None
    if _bar is not None:
        _bar.close()
    _bar = bar
    return bar


class Sign:
    """Stands in for sight.TkSign: the eye in the bar. Opens a bar if subtitles are off; the old red sign if that fails."""

    def __init__(self, fallback):
        self.fallback, self.old = fallback, None
        if _bar is None:
            from . import captions
            if open_bar(captions.CaptionModel(), on_fail=self._use_old) is None:
                self._use_old()

    def _use_old(self):
        self.old = self.old or self.fallback()

    def show(self, paused=False, reason=""):
        now.sight = (reason or "private page") if paused else "on"
        if self.old:
            self.old.show(paused=paused, reason=reason)

    def hide(self):
        now.sight = None
        if self.old:
            self.old.hide()
