"""Hear you while he is talking. The microphone also hears his voice from the speakers, so that is taken out first: we know
exactly what he is playing, and WebRTC's echo canceller (the one in web browsers) subtracts it.

Only sound that still has a voice in it afterwards goes to Google. If his own words come back anyway (very loud speakers), the
old rule returns for the rest of the run: the microphone is shut while he talks."""
import re
import threading
from collections import deque

import numpy as np

from . import config

RATE, FRAME = 16000, 160  # the canceller works in steps of 10 ms
VOICED = 0.6  # the voice detector's score that counts as speech
START = 3  # 32 ms pieces of speech in a row before it counts as you
BEFORE = 4  # 128 ms blocks sent along from before that, so your first word is whole
CUT_AFTER = 13  # 32 ms pieces in a row (0.4 s) that stop him on this PC with headphones: a cough or a click is shorter
AFTER = 8  # quiet blocks (about 1 s) sent after it, so Google hears that you have finished


class TalkOver:
    """`played` is fed by the speaker thread, `feed` by the microphone thread."""

    def __init__(self, vad, canceller=None):
        self.vad, self.apm = vad, canceller or _canceller()
        self.headphones = False  # his voice cannot reach the microphone
        self.cut_now = False  # you have been talking long enough over him
        self.leaks = 0  # times his own words came back as yours
        self._far, self._near, self._clean = deque(maxlen=200), np.empty(0, np.int16), np.empty(0, np.int16)
        self._rest = np.empty(0, np.int16)
        self._lock = threading.Lock()
        self._before, self._run, self._after = deque(maxlen=BEFORE), 0, 0

    def played(self, samples, rate):
        """What the speakers get, as int16."""
        at = np.arange(0, len(samples), rate / RATE)
        x = np.interp(at, np.arange(len(samples)), samples).astype(np.int16)
        with self._lock:
            x = np.concatenate([self._rest, x])
            whole = len(x) - len(x) % FRAME
            self._far.extend(x[i:i + FRAME] for i in range(0, whole, FRAME))
            self._rest = x[whole:]

    def _cancel(self, block):
        self._near = np.concatenate([self._near, block])
        out = []
        while len(self._near) >= FRAME:
            near, self._near = self._near[:FRAME], self._near[FRAME:]
            with self._lock:
                far = self._far.popleft() if self._far else np.zeros(FRAME, np.int16)
            out.append(self.apm(far, near))
        self._clean = np.concatenate([self._clean, *out])
        ready, self._clean = self._clean[:len(block)], self._clean[len(block):]
        return np.concatenate([np.zeros(len(block) - len(ready), np.int16), ready])  # only the first block is short

    def feed(self, block, talking, lift=1.0):
        """One microphone block (int16). While he talks: the blocks to send now, his voice taken out ([] = you said nothing).
        Else None: send the block itself. `lift`: how much the PC's own ears lift this microphone."""
        clean = self._cancel(block)
        if not talking:
            self.cut_now = False
            self._before.clear()
            self._run = self._after = 0
            return None
        loud = np.clip(clean.astype(np.float32) * lift / 32768.0, -1, 1)
        voiced = False
        for i in range(0, len(loud) - 511, 512):
            self._run = self._run + 1 if float(self.vad.process(loud[i:i + 512])) >= VOICED else 0
            voiced = voiced or self._run >= START
            self.cut_now = self.cut_now or self._run == CUT_AFTER
        if voiced:
            out, self._after = [*self._before, clean], AFTER
            self._before.clear()
            return out
        if self._after:
            self._after -= 1
            return [clean]
        self._before.append(clean)
        return []


def headphones() -> bool:
    """With headphones his voice never reaches the microphone, and the canceller would only thin yours (about 3 dB, measured with no
    echo at all). Judged by the name of the playing device; many gaming headsets call themselves "Speakers", so HEADSET=1 in .env."""
    if config.HEADSET:
        return config.HEADSET != "0"
    try:
        import sounddevice as sd
        return bool(re.search(r"head ?(set|phone)|earphone|earbud", sd.query_devices(kind="output")["name"], re.I))
    except Exception:
        return False  # not known: taking out an echo that is not there costs less than hearing himself


def talk_over(vad):
    """The one a conversation uses: without echo removal when you wear headphones."""
    worn = headphones()
    talk = TalkOver(vad, canceller=(lambda far, near: near) if worn else None)
    talk.headphones = worn
    return talk


def _canceller():
    from livekit import rtc
    apm = rtc.AudioProcessingModule(echo_cancellation=True)

    def step(far, near):
        apm.process_reverse_stream(rtc.AudioFrame(bytearray(far.tobytes()), RATE, 1, FRAME))
        frame = rtc.AudioFrame(bytearray(near.tobytes()), RATE, 1, FRAME)
        apm.process_stream(frame)
        return np.frombuffer(bytes(frame.data), dtype=np.int16)
    return step
