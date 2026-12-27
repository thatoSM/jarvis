"""Screen sight for Gemini Live: while a PC task runs, about one picture of your screen per second goes to Gemini, so it can
see what the element list (pc_look) cannot show (images, layouts, colours, a page that is still loading).

Rules, all decided here in code and not left to the model:
  * pictures are sent ONLY while a PC task runs (and for SIGHT_TAIL seconds after a step), never while he is just chatting
  * a picture identical to the last one is not sent again
  * pictures live in memory only: they are never written to disk (no file, no temp file, no log)
  * a small "Jarvis can see your screen" sign shows while it is on
  * it pauses (sends nothing) while a password field or a banking / sign-in page is in front: see is_sensitive()
  * SIGHT=0 in .env turns all of it off; Live then works exactly as before
The pictures go to Google together with your voice (same connection as the audio): see the README privacy note."""
import io
import queue
import re
import sys
import threading
import time

from . import chesspage, config, fileguard, gamemode, identity, tkhost

# A window title or page with one of these words pauses sight. Whole words only. SIGHT_BLOCK_WORDS in .env adds more.
BLOCK_WORDS = (
    "bank", "banking", "fnb", "absa", "nedbank", "capitec", "standard bank", "investec", "tymebank", "discovery bank",
    "paypal", "payfast", "paystack", "wise", "credit card", "card number", "cvv", "payment", "checkout",
    "password", "passwords", "sign in", "log in", "login", "keepass", "bitwarden", "1password", "lastpass", "otp", "efiling",
    "inprivate", "incognito", "private browsing",
)
SIGNATURE = (32, 18)  # a picture this small is compared to the last one to see whether anything changed
CHANGE_LIMIT = 2.0  # mean brightness difference (0-255) below this = "unchanged": too small to matter


def _has_word(text, words):
    low = (text or "").lower()
    return next((w for w in words if re.search(r"(?<![a-z0-9])" + re.escape(w) + r"(?![a-z0-9])", low)), None)


def block_words():
    return BLOCK_WORDS + tuple(config.SIGHT_BLOCK_WORDS)


def is_sensitive(title, elements=()):
    """Why sight must pause right now, or None. title = the title of the window in front; elements = the last pc_look list
    (x, y, kind, name, extra, window). A password field on screen counts only when it is in the window that is in front."""
    if fileguard.secret_title(title):
        return "a secret file (.env, key or password) is in front"
    if chesspage.chess_title(title):
        return "a chess page is in front"  # no pictures of a board go to a model
    word = _has_word(title, block_words())
    if word:
        return f"'{word}' page in front"
    for el in elements:
        name, extra, window = el[3], el[4], el[5] if len(el) > 5 else ""
        secret = "password" in extra or _has_word(name, ("password", "passcode", "passphrase", "pin code", "cvv", "cvc", "security code", "card number", "one-time code", "otp"))
        if secret and (not title or not window or window.lower() in title.lower() or title.lower() in window.lower()):
            return "a password field is on screen"
    return None


# ---------- grabbing a picture (memory only) ----------
def picture_block(title, elements=()):
    """is_sensitive, plus a secret file that can be seen behind the front window: a picture of the screen would show it."""
    return is_sensitive(title, elements) or ("a secret file is on screen" if fileguard.visible_secret() else None)


def foreground_title():
    """The title of the window in front (Windows only; '' elsewhere or on any error)."""
    if sys.platform != "win32":
        return ""
    try:
        import ctypes
        user32 = ctypes.windll.user32
        hwnd = user32.GetForegroundWindow()
        buf = ctypes.create_unicode_buffer(512)
        user32.GetWindowTextW(hwnd, buf, 512)
        return buf.value
    except Exception:
        return ""


def to_jpeg(image):
    """A PIL image -> (jpeg bytes, signature). Scaled to SIGHT_WIDTH pixels wide: small enough for one second of video."""
    import numpy as np
    img = image.convert("RGB")
    if img.width > config.SIGHT_WIDTH:
        img = img.resize((config.SIGHT_WIDTH, max(1, round(img.height * config.SIGHT_WIDTH / img.width))))
    sig = np.asarray(img.convert("L").resize(SIGNATURE), dtype=np.int16)
    buf = io.BytesIO()  # in memory only
    img.save(buf, "JPEG", quality=config.SIGHT_JPEG_QUALITY)
    return buf.getvalue(), sig


def grab_screen():
    if gamemode.active():
        raise RuntimeError("no screen pictures in game mode")
    from PIL import ImageGrab
    return to_jpeg(ImageGrab.grab())


def image_bytes_to_jpeg(data):
    """A screenshot that Windows-MCP returned (PNG or JPEG bytes) -> (jpeg bytes, signature)."""
    from PIL import Image
    return to_jpeg(Image.open(io.BytesIO(data)))


def changed(sig_a, sig_b):
    if sig_a is None or sig_b is None:
        return True
    import numpy as np
    return float(np.abs(sig_a - sig_b).mean()) >= CHANGE_LIMIT


# ---------- the sign ----------
class TkSign:
    """A small always-on-top label at the top of the screen. Needs a desktop; if tkinter cannot start, it silently does nothing
    (the console line is printed anyway). Lives in the shared tk thread (jarvis/tkhost.py) and is only hidden, never destroyed."""

    def __init__(self):
        self._win = self._label = None  # only touched inside the tk thread
        tkhost.on_shutdown(self._drop)

    def _drop(self):
        self._win = self._label = None

    def show(self, paused=False, reason=""):
        what = "paused" if paused else "on"
        tkhost.post(lambda root: self._apply(root, what, reason))

    def hide(self):
        tkhost.post(lambda root: self._win is not None and self._win.withdraw())

    def _apply(self, root, what, reason):
        import tkinter as tk
        if self._win is None:
            self._win = tkhost.toplevel(root)
            self._win.overrideredirect(True)
            self._win.attributes("-topmost", True)
            self._label = tk.Label(self._win, text="", font=("Segoe UI", 11, "bold"), fg="white", padx=12, pady=4)
            self._label.pack()
        self._label.config(text=identity.show("\u25cf Jarvis can see your screen" if what == "on" else f"\u275a\u275a Jarvis sight paused ({reason})"),
                           bg="#0b5fff" if what == "on" else "#555555")
        self._win.update_idletasks()
        self._win.geometry(f"+{max(0, (self._win.winfo_screenwidth() - self._win.winfo_reqwidth()) // 2)}+4")
        self._win.deiconify()
        tkhost.leave_out_of_pictures(self._win)


# ---------- the sender ----------
class Sight:
    """send(jpeg_bytes) delivers one picture to Live. active() says whether a PC task is running. The rest can be faked."""

    def __init__(self, send, active, grab=None, title=None, elements=None, sign=None, clock=time.monotonic, say=print,
                 interval=None):
        self.send, self.active = send, active
        self.grab = grab or grab_screen
        self.title = title or foreground_title
        self.elements = elements or (lambda: ())
        self.sign = sign
        self.clock, self.say = clock, say
        self.interval = interval if interval is not None else 1.0 / max(0.1, config.SIGHT_FPS)
        self.sent = self.skipped_same = self.skipped_private = 0
        self._last_sig = None
        self._stop = threading.Event()
        self._thread = None
        self._state = None  # None / "on" / "paused": what the sign shows
        self.paused_reason = None
        self._lock = threading.Lock()

    def start(self):
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="live-sight")
        self._thread.start()
        set_current(self)

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=3)
        self._show(None)
        if current() is self:
            set_current(None)

    def _run(self):
        while not self._stop.wait(self.interval):
            try:
                self.tick()
            except Exception as err:  # a failed grab must never end the conversation
                self.say(f"(sight: {type(err).__name__}: {str(err)[:80]})")

    def _show(self, state, reason=""):
        if state == self._state:
            return
        self._state = state
        if state == "on":
            self.say("[sight] Jarvis can see your screen")
        elif state == "paused":
            self.say(f"[sight] paused: {reason}")
        elif self.sent:
            self.say(f"[sight] off ({self.sent} pictures sent, none saved)")
        if self.sign is not None:
            try:
                self.sign.hide() if state is None else self.sign.show(paused=state == "paused", reason=reason)
            except Exception:
                pass

    def tick(self):
        """One second of sight. Returns what happened: 'idle', 'private', 'same' or 'sent'."""
        if not self.active():
            self._show(None)
            self._last_sig = None  # the next task starts with a fresh picture
            return "idle"
        why = "game mode" if gamemode.active() else picture_block(self.title(), self.elements())
        if why:
            self.skipped_private += 1
            self.paused_reason = why
            self._last_sig = None
            self._show("paused", why)
            return "private"
        self.paused_reason = None
        jpeg, sig = self.grab()
        self._show("on")
        if not changed(self._last_sig, sig):
            self.skipped_same += 1
            return "same"
        self._last_sig = sig
        self.send(jpeg)
        self.sent += 1
        return "sent"

    def look_now(self):
        """You asked about your screen: send what is on it this moment, so he never answers from an old picture."""
        if gamemode.active() or picture_block(self.title(), self.elements()):
            return False
        try:
            jpeg, sig = self.grab()
        except Exception as err:
            self.say(f"(sight: {type(err).__name__})")
            return False
        with self._lock:
            self._last_sig = sig
        self.send(jpeg)
        self.sent += 1
        return True

    def offer_screenshot(self, data):
        """pc_look got a screenshot with the element list: send it at once (not tied to the 1 per second clock).
        Returns True when sent."""
        if not self.active() or gamemode.active() or picture_block(self.title(), self.elements()):
            return False
        try:
            jpeg, sig = image_bytes_to_jpeg(data)
        except Exception as err:
            self.say(f"(sight: could not read the screenshot: {type(err).__name__})")
            return False
        with self._lock:
            self._last_sig = sig
        self.send(jpeg)
        self.sent += 1
        return True


# The Sight of the running Live conversation (None otherwise). pc_look asks it for a screenshot.
_current = None


def current():
    return _current


def set_current(sight):
    global _current
    _current = sight


def wants_screenshot():
    """pc_look asks Windows-MCP for a screenshot only when a Live conversation is watching and not paused."""
    s = _current
    return bool(s is not None and config.SIGHT_SHOTS and s.active())
