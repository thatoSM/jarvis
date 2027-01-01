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
from collections import deque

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
RECENT_BLOCKS = 75  # ~2.4 s given to Whisper when a short phrase cannot be cut out
LONG_EVERY = 16  # ~0.5 s: how often the last stretch of any talk is looked at, for the name AND "stop"
TOLD_TAILS = (30400, 24000)  # 1.9 and 1.5 s: over another voice, which length lets Whisper write your words varies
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


def _ends_in_stop(words):
    return any(stopflag.is_stop_phrase(" ".join(words[-n:])) for n in (1, 2, 3) if len(words) >= n)


def _stop_after_name(text):
    """"... hey Jarvis, stop ..." inside other talk: a stop word right after his name."""
    found = list(followup._JARVIS.finditer(text or ""))
    after = _words(text[found[-1].end():])[:3] if found else []
    return any(stopflag.is_stop_phrase(" ".join(after[:n])) for n in range(1, len(after) + 1))


def decide_mixed(text, spoken="", strong=False, need_stop=False) -> str | None:
    """For audio where his voice or a video overlaps yours. The name counts, if HE did not just say it. With `strong` (the wake
    model was sure for one block) "stop" at the end counts too: Whisper loses the name under noise. `need_stop`: only the name
    followed by "stop", for talk that nothing else pointed at."""
    named = followup.mentions_wake(text) and not followup.mentions_wake(" ".join(_words(spoken)[-OWN_TAIL_WORDS * 2:]))
    if named and _stop_after_name(text):
        return "voice (Whisper heard stop): 'stop'"
    if need_stop:
        return None
    if named:
        return f"voice (Whisper confirmed jarvis): {text.strip()!r}"
    words = _words(text)
    if strong and words and _ends_in_stop(words) and not is_his_own(words[-1], spoken):
        return "voice (Whisper heard stop): 'stop'"
    return None


class WordStopWatcher:
    """Cuts short phrases out of the mic stream, asks Whisper about each, and calls on_stop(reason) for a stop command."""
    COOLDOWN = 1.0

    def __init__(self, mic, transcribe, on_stop, spoken=lambda: "", vad=None, boost=None, clock=time.monotonic, enabled=None,
                 long_talk=False, told=None):
        self.long_talk = long_talk  # Live: also look inside any talk, not only phrases cut out at a pause
        self.told = told  # Whisper told to expect the name and "stop": over a video it writes only the video otherwise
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

    def check(self, frames, score=None, need_stop=False):
        """Ask Whisper about the last couple of seconds: the wake model half-heard its name (`score`), or talk never paused."""
        audio = np.concatenate(frames)
        if self.boost is not None:
            audio = self.boost(audio)
        strong = score is not None and score >= config.WAKE_STRONG
        hear = self.told if need_stop and self.told else self.transcribe
        for clip in [audio, *(audio[-n:] for n in TOLD_TAILS)] if hear is self.told else [audio]:
            self.asked += 1
            text = hear(clip) or ""
            if reason := decide_mixed(text, self.spoken() or "", strong=strong, need_stop=need_stop):
                break
        if reason is None:
            if score is not None or followup.mentions_wake(text):  # a near miss is written down; a video's talk is not
                why = ("no name heard" if not followup.mentions_wake(text)
                       else "no stop after the name" if need_stop else "he had just said his name himself")
                print(f"[stop] near miss: wake score {'none' if score is None else f'{score:.2f}'}, "
                      f"Whisper wrote {followup.from_name(text)[:80] if followup.mentions_wake(text) else text[-80:]!r}, "
                      f"not a stop: {why}")
            return False
        if self.clock() < getattr(self, "_quiet_until", 0.0):
            return False
        self.fired += 1
        self._quiet_until = self.clock() + self.COOLDOWN
        self.on_stop(reason)
        return True

    def check_async(self, frames, score=None, need_stop=False):
        """Never blocks the mic thread; one check at a time."""
        if not self._checking.acquire(blocking=False):
            if score is not None:
                print(f"[stop] near miss: wake score {score:.2f}, not checked: Whisper was still on the check before")
            return

        def run():
            try:
                if not self._stop.is_set():
                    began = time.monotonic()
                    self.check(frames, score, need_stop)
                    if need_stop:  # the rolling look may take at most half of the processor's time
                        self._stop.wait(time.monotonic() - began)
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
            skipping = False  # inside talk that was already too long: no short phrase until a real pause
            recent, unlooked, talk = deque(maxlen=RECENT_BLOCKS), 0, False
            with self.mic.listen("float32") as stream:
                while not self._stop.is_set():
                    block, _ = stream.read(BLOCK)
                    frame = np.asarray(block, dtype=np.float32).reshape(-1)
                    is_voice = float(vad.process(frame)) >= SPEECH_PROB
                    recent.append(frame)
                    unlooked, talk = unlooked + 1, talk or is_voice
                    if self.long_talk and talk and unlooked >= (LONG_EVERY if self.told else 3 * LONG_EVERY):
                        unlooked, talk = 0, False
                        self.check_async(list(recent), need_stop=True)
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
