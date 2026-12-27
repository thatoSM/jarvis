"""Backup way to stop him by voice: Whisper hears "stop" or "jarvis" while he is thinking, working or talking.

WHY: the wake model needs a score of INTERRUPT_THRESHOLD (0.70) to stop him, because his own voice is in the mic. Your real
"hey jarvis" scores 0.19-0.59 at 12-16x gain (data/wake-triggers.csv), so it often misses. A short phrase that Whisper
writes down as "stop" / "jarvis" does not depend on that score.

How his own voice is kept from triggering it (all three must pass):
  1. only a SHORT phrase is looked at (0.2-2.5 s). His sentences are longer, so they are dropped without Whisper.
  2. the text must be a stop command ("stop", "cancel", "never mind"...) or just his name ("hey jarvis"), in at most
     MAX_WORDS words.
  3. the text must not be what he is saying right now: it is compared with the last words he spoke. "I'm Jarvis, ..." said
     by him is therefore never a stop; the same words said by you while he is silent are.
The mic thread only cuts phrases; the decision logic is `decide()`, which the tests call directly (no mic, no Whisper)."""
import re
import threading
import time

import numpy as np

from . import config, followup, stopflag

SAMPLE_RATE = 16000
BLOCK = 512  # silero-vad judges 32 ms windows
SPEECH_PROB = 0.5
PAUSE_BLOCKS = 10  # ~0.3 s of quiet ends a phrase
MIN_VOICED = 6  # ~0.2 s of voice: shorter is a click, not a word
MAX_BLOCKS = 80  # ~2.5 s: longer is talk (his voice, the TV), dropped without asking Whisper
PRE_ROLL = 3
MAX_WORDS = 8
OWN_TAIL_WORDS = 15  # how much of his latest speech "what he is saying right now" means
_CALLING = {"hey", "hi", "yo", "ok", "okay", "please", "wait", "no", "excuse", "me"}  # words that only call him


def _words(text):
    return re.findall(r"[a-z']+", (text or "").lower())


def is_his_own(text, spoken):
    """True when `text` is inside the last words he spoke (his own voice picked up by the mic)."""
    heard = _words(text)
    tail = _words(spoken)[-OWN_TAIL_WORDS:]
    if not heard or not tail:
        return False
    n = len(heard)
    return any(tail[i:i + n] == heard for i in range(len(tail) - n + 1))


def decide(text, spoken="") -> str | None:
    """None = ignore. Otherwise the reason for stopping."""
    words = _words(text)
    if not words or len(words) > MAX_WORDS:
        return None
    if stopflag.is_stop_phrase(text):
        why = "stop"
    elif _just_the_name(text):
        why = "jarvis"
    else:
        return None
    if is_his_own(text, spoken):
        return None
    return f"voice (Whisper heard {why}): {text.strip()!r}"


def _just_the_name(text):
    """"Jarvis!" or "hey Jarvis". WHY: "Open, Jarvis" or "Jarvis, what's on the camera?" is something you are asking for, and
    stopping on it cancelled the very job the sentence asked for (07:50:24 on 27 December)."""
    if not followup.mentions_wake(text):
        return False
    return not [w for w in _words(followup._JARVIS.sub(" ", text)) if w not in _CALLING]


def decide_mixed(text, spoken="") -> str | None:
    """For audio where his voice and yours overlap (loud speakers): only the name counts, and only if HE did not just say it."""
    if not followup.mentions_wake(text) or followup.mentions_wake(" ".join(_words(spoken)[-OWN_TAIL_WORDS * 2:])):
        return None
    return f"voice (Whisper confirmed jarvis): {text.strip()!r}"


class WordStopWatcher:
    """Cuts short phrases out of the mic stream, asks Whisper about each, and calls on_stop(reason) for a stop command."""
    COOLDOWN = 1.0

    def __init__(self, mic, transcribe, on_stop, spoken=lambda: "", vad=None, boost=None, clock=time.monotonic, enabled=None):
        self.mic, self.transcribe, self.on_stop, self.spoken = mic, transcribe, on_stop, spoken
        self._vad, self.boost, self.clock = vad, boost, clock
        self.enabled = config.WORD_STOP if enabled is None else enabled
        self._stop = threading.Event()
        self._thread = None
        self.fired = 0
        self.asked = 0  # how many phrases went to Whisper (a cost number: his own talk is dropped before this)
        self._checking = threading.Lock()

    def start(self):
        if not self.enabled or self.transcribe is None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="word-stop")
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _make_vad(self):
        if self._vad is None:
            from silero_vad_lite import SileroVAD
            self._vad = SileroVAD(SAMPLE_RATE)  # its own copy: the wake listener's one runs on another thread
        return self._vad

    def handle_phrase(self, audio):
        """One cut phrase (float32 audio). Returns True if it stopped him."""
        if self.clock() < getattr(self, "_quiet_until", 0.0):
            return False
        if self.boost is not None:
            audio = self.boost(audio)
        self.asked += 1
        reason = decide(self.transcribe(audio) or "", self.spoken() or "")
        if reason is None:
            return False
        self.fired += 1
        self._quiet_until = self.clock() + self.COOLDOWN
        self.on_stop(reason)
        return True

    def check(self, frames):
        """The wake model half-heard its name during his reply: ask Whisper about the last couple of seconds."""
        audio = np.concatenate(frames)
        if self.boost is not None:
            audio = self.boost(audio)
        self.asked += 1
        reason = decide_mixed(self.transcribe(audio) or "", self.spoken() or "")
        if reason is None or self.clock() < getattr(self, "_quiet_until", 0.0):
            return False
        self.fired += 1
        self._quiet_until = self.clock() + self.COOLDOWN
        self.on_stop(reason)
        return True

    def check_async(self, frames):
        """Never blocks the mic thread; one check at a time."""
        if not self._checking.acquire(blocking=False):
            return

        def run():
            try:
                if not self._stop.is_set():
                    self.check(frames)
            except Exception as err:
                print(f"(voice stop check failed: {err})")
            finally:
                self._checking.release()
        threading.Thread(target=run, daemon=True, name="stop-check").start()

    def _run(self):
        try:
            vad = self._make_vad()
            vad.reset()
            before, phrase, voiced, quiet = [], [], 0, 0
            skipping = False  # inside talk that was already too long: ignore it until a real pause
            with self.mic.listen("float32") as stream:
                while not self._stop.is_set():
                    block, _ = stream.read(BLOCK)
                    frame = np.asarray(block, dtype=np.float32).reshape(-1)
                    is_voice = float(vad.process(frame)) >= SPEECH_PROB
                    if skipping:
                        if not is_voice:
                            quiet += 1
                            skipping = quiet < PAUSE_BLOCKS
                        else:
                            quiet = 0
                        continue
                    if is_voice:
                        if not phrase:
                            phrase = list(before)
                        phrase.append(frame)
                        voiced, quiet = voiced + 1, 0
                    elif phrase:
                        phrase.append(frame)
                        quiet += 1
                    else:
                        before = (before + [frame])[-PRE_ROLL:]
                    if phrase and (quiet >= PAUSE_BLOCKS or len(phrase) >= MAX_BLOCKS):
                        short = len(phrase) < MAX_BLOCKS
                        if short and voiced >= MIN_VOICED:
                            self.handle_phrase(np.concatenate(phrase))
                        skipping = not short and quiet < PAUSE_BLOCKS  # too long: its rest is talk too
                        phrase, voiced, quiet, before = [], 0, 0, []
        except Exception as err:
            if not self._stop.is_set():
                print(f"(voice stop by words ended: {err})")


class Both:
    """Several stop watchers started and stopped together (the wake-model one and this one)."""

    def __init__(self, *watchers):
        self.watchers = [w for w in watchers if w is not None]

    def start(self):
        for w in self.watchers:
            w.start()

    def stop(self):
        for w in self.watchers:
            w.stop()
