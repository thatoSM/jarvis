"""Ways to stop Jarvis while he works in a Live conversation. All of them end in jarvis/stopflag.py.

  * voice:  "hey jarvis" heard by the LOCAL wake model (no internet, so it is fast) at the higher INTERRUPT_THRESHOLD,
            because his own voice is in the mic. Works while he talks AND while a PC task runs.
  * Esc twice: two Esc presses within ESC_TWICE_SECONDS (pynput). One Esc is left alone: apps use it all the time.
  * mouse:  you move the mouse (not Jarvis's own clicks) = the next PC action waits until the mouse is still.

The decision logic (EscTwice, MouseGuard) has no hardware in it, so the tests feed it fake key presses and mouse moves."""
import threading
import time
from collections import deque

from . import config, stopflag
from .bargein import CHECK_AFTER_FRAMES, CHECK_FRAMES


class EscTwice:
    def __init__(self, window=None):
        self.window = config.ESC_TWICE_SECONDS if window is None else window
        self.last = None

    def feed(self, now) -> bool:
        """Call for every Esc press. True on the second press inside the window."""
        if self.last is not None and now - self.last <= self.window:
            self.last = None
            return True
        self.last = now
        return False


class MouseGuard:
    """Tells your hand from Jarvis's: movement while one of OUR actions runs (stopflag.acting) is ignored."""

    def __init__(self, min_px=None, pause=None, acting=stopflag.is_acting, on_pause=None):
        self.min_px = config.MOUSE_MOVE_PX if min_px is None else min_px
        self.pause = config.MOUSE_PAUSE_SECONDS if pause is None else pause
        self.acting, self.on_pause = acting, on_pause or stopflag.pause_for
        self.anchor, self.last_event = None, 0.0

    def feed(self, x, y, now) -> bool:
        """Call for every mouse-move event. True when this move paused the actions."""
        if self.acting(now) or self.anchor is None or now - self.last_event > 0.5:
            self.anchor = (x, y)  # our own movement, or a fresh start: not a push by you
            self.last_event = now
            return False
        self.last_event = now
        if max(abs(x - self.anchor[0]), abs(y - self.anchor[1])) >= self.min_px:
            self.anchor = (x, y)
            self.on_pause(self.pause, now)
            return True
        return False


class InputWatcher:
    """Esc-twice and mouse watching through pynput, on its own threads. start() returns False if pynput cannot run
    (no desktop, e.g. in the cloud): voice stop still works then."""

    def __init__(self, on_stop, esc=None, mouse=None, clock=time.monotonic):
        self.on_stop = on_stop
        self.esc = esc or EscTwice()
        self.mouse = mouse or MouseGuard()
        self.clock = clock
        self._listeners = []

    def start(self) -> bool:
        try:
            from pynput import keyboard, mouse
            kb = keyboard.Listener(on_press=self._key)
            ms = mouse.Listener(on_move=lambda x, y: self.mouse.feed(x, y, self.clock()))
            for lst in (kb, ms):
                lst.daemon = True
                lst.start()
                self._listeners.append(lst)
            self._esc_key = keyboard.Key.esc
            return True
        except Exception as err:  # no display / no permission
            print(f"(Esc-twice and mouse pause are off: {err})")
            return False

    def _key(self, key):
        if key == getattr(self, "_esc_key", None) and self.esc.feed(self.clock()):
            self.on_stop("Esc twice")

    def stop(self):
        for lst in self._listeners:
            try:
                lst.stop()
            except Exception:
                pass
        self._listeners = []


class VoiceStopWatcher:
    """Runs the wake model on the shared mic in a thread for as long as a Live conversation lasts.
    `detector` is a bargein.WakeInterrupt (already wired to the wake model). Fires `on_stop("voice")` right away
    (about 0.2-0.4 s after "hey jarvis" ends), then ignores the mic for COOLDOWN so one phrase fires once."""
    COOLDOWN = 1.0

    def __init__(self, mic, detector, on_stop, clock=time.monotonic, words=None):
        self.mic, self.detector, self.on_stop, self.clock = mic, detector, on_stop, clock
        self.words = words  # the WordStopWatcher asked when the score is only a "maybe" (one strong block, or weak ones)
        self._stop = threading.Event()
        self._thread = None
        self.fired = 0

    def start(self):
        self.detector.reset()
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="live-voice-stop")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self):
        quiet_until = 0.0
        heard, check_in, score = deque(maxlen=CHECK_FRAMES), None, 0.0
        try:
            with self.mic.listen("float32") as stream:
                while not self._stop.is_set():
                    block, _ = stream.read(512)
                    if self.clock() < quiet_until:
                        continue
                    frame = block.reshape(-1).copy()
                    heard.append(frame)
                    fired = self.detector.feed(frame)
                    if getattr(self.detector, "maybe", False):
                        self.detector.maybe = False
                        score = max(score, self.detector.maybe_score)
                        self.detector.maybe_score = 0.0
                        if check_in is None:
                            check_in = CHECK_AFTER_FRAMES  # let "stop" finish before Whisper listens
                    if check_in is not None and not fired:
                        check_in -= 1
                        if check_in <= 0:
                            if self.words is not None:
                                self.words.check_async(list(heard), score)
                            else:
                                print(f"[stop] near miss: wake score {score:.2f}, not a stop: no Whisper check (WORD_STOP=0)")
                            check_in, score = None, 0.0
                    if fired:
                        check_in, score = None, 0.0
                        self.fired += 1
                        self.on_stop("voice: hey jarvis")
                        self.detector.reset()
                        quiet_until = self.clock() + self.COOLDOWN
        except Exception as err:
            if not self._stop.is_set():
                print(f"(live: voice stop watcher ended: {err})")
