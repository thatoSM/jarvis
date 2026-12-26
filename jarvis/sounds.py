"""Little sounds, generated with numpy (no files to download):
  chime  - a two-note "ding" when "hey jarvis" is heard
  thinking - a very soft hum that loops from the end of your sentence until Jarvis's first word
The thinking hum runs on its own audio stream, so speech (played with sd.play) can start without it getting in the way.
It fades out in 60 ms instead of cutting off, which would click."""
import threading
import time

import numpy as np

from . import config, quiet

RATE = 24000  # same as Kokoro, so one audio device setting serves both
FADE_SECONDS = 0.06


def make_chime(rate=RATE, gain=0.3):
    """Two short rising notes (E5 then B5), each fading away like a bell."""
    parts = []
    for freq in (659.3, 987.8):
        t = np.arange(int(rate * 0.14)) / rate
        envelope = np.minimum(t / 0.005, 1.0) * np.exp(-t * 22)  # 5 ms attack so it doesn't click, then a decay
        parts.append(np.sin(2 * np.pi * freq * t) * envelope)
    return (np.concatenate(parts) * gain).astype(np.float32)


def make_beep(rate=RATE, gain=0.2, seconds=0.09):
    """One short high blip (A5): "the mic is open, talk now". Different from the two-note ding on purpose."""
    t = np.arange(int(rate * seconds)) / rate
    envelope = np.minimum(t / 0.005, 1.0) * np.minimum((seconds - t) / 0.02, 1.0)  # soft edges: no click
    return (np.sin(2 * np.pi * 880 * t) * envelope * gain).astype(np.float32)


def make_thinking_loop(rate=RATE, gain=0.05, seconds=1.8):
    """A low hum that swells and fades once per loop. The volume is zero at both ends, so looping has no seam."""
    t = np.arange(int(rate * seconds)) / rate
    swell = np.sin(np.pi * t / seconds) ** 2
    tone = np.sin(2 * np.pi * 196 * t) + 0.5 * np.sin(2 * np.pi * 294 * t)  # G3 + D4: calm, not a beep
    return (tone * swell * gain).astype(np.float32)


class _Loop:
    """Plays a mono loop with a volume that glides to a target. fill() is the audio callback's job, kept free of sounddevice so tests can call it."""

    def __init__(self, loop, rate):
        self.loop, self.rate, self.pos = loop, rate, 0
        self.gain, self.target = 0.0, 1.0
        self.step = 1.0 / (FADE_SECONDS * rate)

    def fill(self, frames):
        idx = (self.pos + np.arange(frames)) % len(self.loop)
        self.pos = (self.pos + frames) % len(self.loop)
        delta = self.step if self.target > self.gain else -self.step
        ramp = np.clip(self.gain + np.cumsum(np.full(frames, delta)), 0.0, 1.0)
        self.gain = float(ramp[-1])
        return self.loop[idx] * ramp

    @property
    def silent(self):
        return self.target == 0.0 and self.gain <= 0.0


class Cues:
    def __init__(self, sd=None, chime=None, thinking=None):
        self._sd = sd
        self.chime_on = config.WAKE_CHIME if chime is None else chime
        self.thinking_on = config.THINKING_SOUND if thinking is None else thinking
        self._loop = None
        self._stream = None
        self._lock = threading.Lock()
        self.chime_audio = make_chime()
        self.beep_audio = make_beep()
        self.thinking_audio = make_thinking_loop()

    @property
    def sd(self):
        if self._sd is None:
            import sounddevice as sd
            self._sd = sd
        return self._sd

    def chime(self):
        """Play the ding and wait until it has finished, so the microphone is not opened while it still sounds
        (it would hear the ding as the start of your sentence)."""
        if not self.chime_on or quiet.muted():
            return
        try:
            self.sd.play(self.chime_audio, RATE)
            self.sd.wait()
            time.sleep(0.08)  # room echo
        except Exception as err:  # a missing sound card must never stop Jarvis listening
            print(f"(Chime error: {err})")

    def chime_async(self):
        """Start the ding and return at once, so the microphone opens while it plays. WHY: the wake word fires at the end
        of "jarvis"; with a blocking ding, the first 0.4 s of "hey jarvis, what time is it" fell into a deaf mic. The ding
        itself is harmless to the recorder (measured on the PC: voice detector peak 0.20 with ding and hum playing)."""
        if not self.chime_on or quiet.muted():
            return
        try:
            self.sd.play(self.chime_audio, RATE)
        except Exception as err:
            print(f"(Chime error: {err})")

    def beep_async(self):
        """The "talk now" blip of the follow-up window. Starts and returns; the follow-up detector ignores it
        (a pure tone is not a voice)."""
        if not self.chime_on or quiet.muted():
            return
        try:
            self.sd.play(self.beep_audio, RATE)
        except Exception as err:
            print(f"(Beep error: {err})")

    def start_thinking(self):
        if not self.thinking_on or quiet.muted():
            return
        with self._lock:
            if self._stream is not None:
                return
            try:
                loop = _Loop(self.thinking_audio, RATE)
                stream = self.sd.OutputStream(
                    samplerate=RATE, channels=1, dtype="float32",
                    callback=lambda out, frames, t, status: out.__setitem__(slice(None), loop.fill(frames).reshape(-1, 1)))
                stream.start()
                self._loop, self._stream = loop, stream
            except Exception as err:
                print(f"(Thinking sound error: {err})")

    @property
    def thinking(self):
        return self._stream is not None

    def stop_thinking(self):
        """Safe to call any time, from any thread, any number of times."""
        with self._lock:
            loop, stream = self._loop, self._stream
            self._loop = self._stream = None
        if stream is None:
            return
        loop.target = 0.0  # glide to silence; the stream is closed just after, in the background so speech isn't delayed

        def close():
            try:
                time.sleep(FADE_SECONDS + 0.03)
                stream.stop()
                stream.close()
            except Exception as err:
                print(f"(Thinking sound stop error: {err})")
        threading.Thread(target=close, daemon=True).start()
