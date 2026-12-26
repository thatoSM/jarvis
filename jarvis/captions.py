"""Live subtitles: a small movie-style caption bar at the bottom of the screen.

    what you say (grows as you speak)  ->  what Jarvis says (a different colour, one sentence as it starts playing)

How it fits together (three small parts, so the logic can be tested without a screen):
  CaptionModel      pure logic: which words, which colour, how many lines, how faded. No tkinter, no audio.
  CaptionBar        the window itself (tkinter, standard library). Always on top and click-through, so it never
                    steals a click or the keyboard focus.
  PartialCaptioner  while you talk, transcribes the audio so far with the tiny Whisper model (CPU only) so the words
                    appear before you finish. The real answer still comes from the normal Whisper model.
Nothing here may stop Jarvis: every failure becomes one printed line and Jarvis carries on without subtitles.

Toggle: CAPTIONS=0 in .env, or the tray menu "Show captions" (writes data/captions.json, which wins over .env)."""
import json
import re
import sys
import threading
import time
import dataclasses
from dataclasses import dataclass

import numpy as np

from . import config, hud, identity, look, tkhost

SAMPLE_RATE = 16000
# Colours: you = white, words Whisper was unsure of = grey, Jarvis = yellow (the classic subtitle colour)
COLORS = {"heard": "#FFFFFF", "low": "#8C8C8C", "reply": "#FFD84D"}
BACKGROUND = "#101010"
MAX_ALPHA = 0.85  # the "dark translucent" background; the text fades with it


@dataclass
class Word:
    text: str
    prob: float = 1.0  # Whisper's confidence 0-1; 1.0 when unknown (plain text), so nothing is greyed by mistake


@dataclass
class View:
    lines: list  # list of lines; a line is a list of (text, role) with role "heard" | "low" | "reply"
    alpha: float  # 0 = invisible, 1 = fully shown (the window multiplies this by MAX_ALPHA)


def words_from_text(text):
    return [Word(t) for t in text.split()]


def words_from_pairs(pairs):
    """[(word, probability)] from faster-whisper -> [Word]; empty words dropped."""
    return [Word(w.strip(), float(p)) for w, p in pairs if w and w.strip()]


class CaptionModel:
    """What the bar shows right now. Thread-safe: the voice threads write, the window thread reads."""

    def __init__(self, clock=time.monotonic, fade_after=None, fade_seconds=0.6, max_lines=None, line_chars=None, low_conf=None):
        self.clock = clock
        self.fade_after = config.CAPTION_FADE if fade_after is None else fade_after  # seconds of calm before it fades
        self.fade_seconds = fade_seconds
        self.max_lines = config.CAPTION_LINES if max_lines is None else max_lines
        self.line_chars = config.CAPTION_LINE_CHARS if line_chars is None else line_chars
        self.low_conf = config.CAPTION_LOW_CONF if low_conf is None else low_conf
        self._lock = threading.Lock()
        self._heard = []  # [Word]
        self._partial = False
        self._reply = []  # sentences Jarvis has started saying in this reply
        self._show_reply = False
        self._until = 0.0  # visible (full strength) until this time

    # ---- written by the voice threads ----
    def heard(self, words, final=True):
        """What you said. `final=False` = still talking (a partial: it will be replaced by the next one)."""
        if not words:
            return
        with self._lock:
            if identity.is_custom():
                words = [dataclasses.replace(w, text=identity.show(w.text)) for w in words]
            self._heard, self._partial = list(words), not final
            self._show_reply = False
            self._reply = []
            self._until = self.clock() + self.fade_after

    def reply_begin(self):
        with self._lock:
            self._reply = []

    def reply_sentence(self, text, seconds=0.0):
        """Jarvis started saying `text`; it lasts `seconds`, and the 4 s fade starts after it ends."""
        text = identity.show((text or "").strip())
        if not text:
            return
        with self._lock:
            self._reply.append(text)
            self._show_reply = True
            self._until = self.clock() + max(0.0, seconds) + self.fade_after

    def set_reply(self, text, seconds=0.0):
        """Gemini Live: everything Jarvis has said so far in this answer (it grows). Replaces the sentences, keeps the same fade rules."""
        sentences = [x for x in re.split(r"(?<=[.!?])\s+", identity.show((text or "").strip())) if x]
        if not sentences:
            return
        with self._lock:
            self._reply, self._show_reply = sentences, True
            self._until = self.clock() + max(0.0, seconds) + self.fade_after

    def clear(self):
        with self._lock:
            self._heard, self._reply, self._show_reply, self._until = [], [], False, 0.0

    # ---- read by the window ----
    def view(self, now=None):
        now = self.clock() if now is None else now
        with self._lock:
            if self._show_reply and self._reply:
                lines = self._reply_lines()
            elif self._heard:
                lines = self._wrap([(w.text, "low" if w.prob < self.low_conf else "heard") for w in self._heard])
                lines = lines[-self.max_lines:]  # a growing partial shows its newest words
            else:
                lines = []
            until = self._until
        if not lines or now >= until + self.fade_seconds:
            return View([], 0.0)
        alpha = 1.0 if now <= until else max(0.0, 1.0 - (now - until) / self.fade_seconds)
        return View(lines, alpha)

    def _reply_lines(self):
        # All sentences of this reply if they fit; otherwise only the sentence being said now (never a half-cut older one)
        tokens = [(w, "reply") for s in self._reply for w in s.split()]
        lines = self._wrap(tokens)
        if len(lines) <= self.max_lines:
            return lines
        lines = self._wrap([(w, "reply") for w in self._reply[-1].split()])
        if len(lines) > self.max_lines:
            lines = lines[:self.max_lines]
            lines[-1] = lines[-1] + [("\u2026", "reply")]  # a very long sentence: show its start, then "..."
        return lines

    def _wrap(self, tokens):
        """Greedy word wrap by character count. Each line is a list of (text, role); spaces sit inside the text."""
        lines, current, size = [], [], 0
        for word, role in tokens:
            extra = len(word) + (1 if current else 0)
            if current and size + extra > self.line_chars:
                lines.append(current)
                current, size, extra = [], 0, len(word)
            current.append(((" " if current else "") + word, role))
            size += extra
        if current:
            lines.append(current)
        return lines


def plain(view):
    """The text of a View, line by line (used by tests and logs)."""
    return ["".join(t for t, _ in line) for line in view.lines]


# ---------- the on/off switch ----------
def settings_path():
    return config.ROOT / "data" / "captions.json"


def is_enabled(path=None, default=None):
    """The tray menu's choice (data/captions.json) wins; otherwise CAPTIONS in .env."""
    default = config.CAPTIONS if default is None else default
    try:
        return bool(json.loads((path or settings_path()).read_text())["enabled"])
    except (OSError, ValueError, KeyError, TypeError):
        return default


def set_enabled(value, path=None):
    path = path or settings_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"enabled": bool(value)}))


def toggle(path=None, default=None):
    """Flip the switch; returns the new state. Called by the tray menu (a different process from Jarvis)."""
    new = not is_enabled(path, default)
    set_enabled(new, path)
    return new


# ---------- the window ----------
WS_EX_LAYERED, WS_EX_TRANSPARENT, WS_EX_TOOLWINDOW, WS_EX_NOACTIVATE = 0x00080000, 0x00000020, 0x00000080, 0x08000000


def click_through_style(style):
    """The Windows extended-style flags that make a window click-through, hidden from Alt-Tab and never focused."""
    return style | WS_EX_LAYERED | WS_EX_TRANSPARENT | WS_EX_TOOLWINDOW | WS_EX_NOACTIVATE


def make_click_through(root):
    """Windows only. Mouse clicks and the keyboard go straight through the bar to whatever is under it."""
    if sys.platform != "win32":
        return False
    import ctypes
    user32 = ctypes.windll.user32
    hwnd = user32.GetParent(root.winfo_id()) or root.winfo_id()
    user32.SetWindowLongW(hwnd, -20, click_through_style(user32.GetWindowLongW(hwnd, -20)))  # -20 = GWL_EXSTYLE
    return True


class CaptionBar:
    """The caption window. It lives in the shared tk thread (jarvis/tkhost.py): tkinter objects must only be touched by the thread
    that made them, so other threads only ever write to the CaptionModel and the tk thread reads it ~15 times a second.
    Closing only hides the window (it is never destroyed), so a later bar reuses the same tk thread safely."""

    def __init__(self, model, enabled=is_enabled, log=print, tick_ms=60):
        self.model, self.enabled, self.log, self.tick_ms = model, enabled, log, tick_ms
        self.error = None
        self._closing = threading.Event()

    def start(self, timeout=5.0):
        """Open the window. Returns True when it is up, False (with a printed reason) when there is no screen etc."""
        self._closing.clear()
        try:
            tkhost.run(self._build, wait=True, timeout=timeout)
        except Exception as err:
            self.error = err
            self.log(f"Captions off: {self.error}")
            return False
        return True

    def close(self):
        self._closing.set()

    def _build(self, root):
        import tkinter as tk
        win = tkhost.toplevel(root)  # hidden: no flash at the wrong place while it is being set up
        win.overrideredirect(True)  # no title bar or border
        win.attributes("-topmost", True)
        win.attributes("-alpha", 0.0)
        win.configure(bg=BACKGROUND)
        text = tk.Text(win, height=self.model.max_lines, width=self.model.line_chars + 6, wrap="none", bd=0,
                       highlightthickness=0, bg=BACKGROUND, fg=COLORS["heard"], cursor="none", state="disabled",
                       font=("Segoe UI", config.CAPTION_FONT_SIZE, "bold"), padx=18, pady=8, takefocus=0)
        text.pack()
        text.tag_configure("center", justify="center")
        for role, color in COLORS.items():
            text.tag_configure(role, foreground=color)
        win.update_idletasks()
        width, height = win.winfo_reqwidth(), win.winfo_reqheight()
        x = max(0, (win.winfo_screenwidth() - width) // 2)
        y = max(0, win.winfo_screenheight() - height - config.CAPTION_BOTTOM_PX)
        win.geometry(f"{width}x{height}+{x}+{y}")
        win.deiconify()
        win.update_idletasks()
        try:
            make_click_through(win)
        except Exception as err:  # a bar you can click is still a working bar
            self.log(f"(Captions: not click-through: {err})")
        state = {"lines": None, "alpha": None}

        def tick():
            if self._closing.is_set():
                win.withdraw()  # hidden, not destroyed: only the tk thread frees tk objects, at exit
                return
            try:
                view = self.model.view() if self.enabled() else View([], 0.0)
                key = [[(t, r) for t, r in line] for line in view.lines]
                if key != state["lines"]:
                    state["lines"] = key
                    text.configure(state="normal")
                    text.delete("1.0", "end")
                    for i, line in enumerate(view.lines):
                        for piece, role in line:
                            text.insert("end", piece, (role, "center"))
                        if i < len(view.lines) - 1:
                            text.insert("end", "\n", "center")
                    text.configure(state="disabled")
                alpha = round(view.alpha * MAX_ALPHA, 2)
                if alpha != state["alpha"]:
                    state["alpha"] = alpha
                    win.attributes("-alpha", alpha)
            except Exception as err:  # never let a drawing problem kill the bar silently
                self.log(f"(Captions: {err})")
            root.after(self.tick_ms, tick)

        root.after(self.tick_ms, tick)


# ---------- partial words while you are still talking ----------
class PartialModel:
    """The tiny Whisper model on the CPU (about 75 MB, downloaded the first time). The GPU is never used for captions."""

    def __init__(self, name=None):
        from faster_whisper import WhisperModel
        self.model = WhisperModel(name or config.CAPTION_MODEL, device="cpu", compute_type="int8", cpu_threads=2)

    def words(self, audio):
        segments, _ = self.model.transcribe(audio, language="en", beam_size=1, word_timestamps=True,
                                            condition_on_previous_text=False)
        return words_from_pairs((w.word, w.probability) for s in segments for w in (s.words or []))


def normalise(audio, target=0.5, max_gain=16.0):
    """Lift a quiet mic (peaks around 0.01) so the tiny model can hear it. Only for captions; the real
    recording is untouched."""
    peak = float(np.max(np.abs(audio))) if len(audio) else 0.0
    if peak <= 0:
        return audio
    return np.clip(audio * min(max_gain, target / peak), -1.0, 1.0).astype(np.float32)


class PartialCaptioner:
    """Runs only while Jarvis is listening to you. Taps the shared mic (a second listener, so nothing changes for the
    real recorder), and every `every` seconds transcribes what you have said so far."""

    def __init__(self, mic, transcribe_words, on_words, every=None, min_level=None, max_seconds=12.0, clock=time.monotonic):
        self.mic, self.transcribe_words, self.on_words = mic, transcribe_words, on_words
        self.every = config.CAPTION_EVERY if every is None else every
        self.min_level = config.FOLLOWUP_MIN_LEVEL if min_level is None else min_level  # quieter than this is not you
        self.max_samples = int(max_seconds * SAMPLE_RATE)
        self.clock = clock
        self.emitted = 0  # how many partials were shown (tests, logs)
        self._stop = threading.Event()
        self._thread = None

    def start(self):
        self.stop()
        self._stop = threading.Event()
        self._thread = threading.Thread(target=self._run, args=(self._stop,), daemon=True, name="caption-partials")
        self._thread.start()

    def stop(self, wait=3.0):
        """Called when you stop talking. Waits for an unfinished transcription so it never competes with the real one."""
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread and thread is not threading.current_thread():
            thread.join(timeout=wait)

    def _run(self, stop):
        chunks, voiced, last_len, last_at = [], False, 0, self.clock()
        try:
            with self.mic.listen() as stream:
                while not stop.is_set():
                    block, _ = stream.read(512)
                    block = np.asarray(block, dtype=np.float32).reshape(-1)
                    chunks.append(block)
                    voiced = voiced or float(np.max(np.abs(block))) >= self.min_level
                    total = sum(len(c) for c in chunks)
                    if not voiced or total - last_len < SAMPLE_RATE // 2 or self.clock() - last_at < self.every:
                        continue
                    audio = np.concatenate(chunks)[-self.max_samples:]
                    last_len, last_at = total, self.clock()
                    words = self.transcribe_words(normalise(audio))
                    if words and not stop.is_set():  # a result that arrives after you stopped talking is dropped
                        self.emitted += 1
                        self.on_words(words)
        except Exception as err:
            if not stop.is_set():
                print(f"(Captions: live words stopped: {err})")


# ---------- the one object the rest of Jarvis talks to ----------
class Captions:
    """main.py, the voice loop and the speaker call these methods; every one is safe to call at any time."""

    def __init__(self, model=None, bar=None, enabled=is_enabled):
        self.model = model or CaptionModel()
        self.bar, self.enabled = bar, enabled
        self.partials = None  # a PartialCaptioner, once attach_mic() has been called
        self.shares_cpu = lambda: True  # True while the real Whisper runs on the CPU too; main.py sets it from the Transcriber

    def attach_mic(self, mic, partial_model=None, log=print):
        """Wake mode: also show words while you are still talking. `partial_model` has .words(audio)."""
        if not config.CAPTION_PARTIALS or mic is None:
            return

        def load():
            try:
                model = partial_model or PartialModel()
                self.partials = PartialCaptioner(mic, model.words, lambda words: self.model.heard(words, final=False))
            except Exception as err:  # no faster-whisper / no network for the first download: final captions still work
                log(f"Live words off ({err}). You still get captions when you finish speaking.")

        threading.Thread(target=load, daemon=True, name="caption-model-load").start()

    def listening(self):
        if self.partials and self.enabled():
            self.partials.start()

    def stopped_listening(self):
        if self.partials:
            # WHY: stop() used to wait up to 3 s for an unfinished tiny.en run, and nothing in the latency line counted it.
            # That wait only protects the real Whisper when both share the CPU; on the GPU it is pure dead time.
            self.partials.stop(wait=3.0 if self.shares_cpu() else 0.0)

    # The app's HUD gets the same words (jarvis/hud.py), also with the subtitles switched off.
    def heard(self, text, words=None):
        hud.heard(text)
        if not self.enabled():
            return
        self.model.heard(words or words_from_text(text or ""), final=True)

    def reply_begin(self):
        hud.answer("")
        self.model.reply_begin()

    # ---- Gemini Live (live.py): its own transcripts, as they arrive ----
    def live_heard(self, text, final=False):
        hud.heard(text)
        if self.enabled() and text and text.strip():
            self.model.heard(words_from_text(text), final=final)

    def live_reply(self, text, seconds=0.0):
        hud.answer(text)
        if self.enabled():
            self.model.set_reply(text, seconds)

    def clear(self):
        """A stop: the words on the bar go at once."""
        self.model.clear()

    def reply_sentence(self, sentence, seconds=0.0):
        hud.answer(sentence, add=True)
        if self.enabled():
            self.model.reply_sentence(sentence, seconds)

    def close(self):
        self.stopped_listening()
        if self.bar:
            self.bar.close()


def start(log=print):
    """Open the bar. Returns a Captions, or None when captions are switched off at start (CAPTIONS=0 and no tray choice)
    or the window can't open. The tray can switch them on or off later without restarting, but only if the bar exists,
    so the bar is created whenever captions aren't impossible; it simply stays invisible while switched off."""
    try:
        model = CaptionModel()
        captions = Captions(model)

        def old_bar():  # the new look broke while running: the classic subtitles take over
            captions.bar = CaptionBar(model, log=log)
            threading.Thread(target=captions.bar.start, daemon=True).start()  # not from inside the tk thread
        captions.bar = look.open_bar(model, log=log, on_fail=old_bar)
        if captions.bar is None:
            captions.bar = CaptionBar(model, log=log)
            if not captions.bar.start():
                return None
        log("Captions on: movie-style subtitles at the bottom of the screen" if is_enabled() else
            "Captions are switched off (tray menu: Show captions, or CAPTIONS=1 in .env)")
        return captions
    except Exception as err:
        log(f"Captions off: {err}")
        return None
