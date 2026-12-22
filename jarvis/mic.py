"""One microphone stream for the whole session: opened once at start, never reopened.

Before, every part opened its own stream: the wake word, the recorder, the follow-up window and barge-in each
opened and closed the mic many times a minute. On Windows the first moments of a freshly opened stream can be
silent or late, so words said right after the mic opened were lost or cut. Now one background thread reads the mic
all the time, and each part (wake word, recorder, barge-in) "tunes in" with listen(). A listener only gets audio
from the moment it tuned in, so nothing Jarvis said earlier can leak into it.

Every listener gets 32 ms float32 frames (512 samples at 16 kHz), the size the voice detector wants."""
import queue
import threading

import numpy as np

from . import look

SAMPLE_RATE = 16000
FRAME = 512  # 32 ms: one silero-vad window
READ_TIMEOUT = 2.0  # no audio for this long = the mic thread died; better an error than a frozen Jarvis


class SharedMic:
    RETRY_SECONDS = 3.0

    def __init__(self, open_stream=None, recover=False):
        self.recover = recover  # True: an unplugged mic (or a sleeping PC) is waited for, not treated as the end
        self.lost = False
        self._open_stream = open_stream or self._real_stream
        self.fallback_stream = None  # tried ONCE when the chosen microphone never worked: the Windows default one
        if open_stream is None:
            from . import micpick
            if micpick.device_index() is not None:
                self.fallback_stream = lambda: self._real_stream(default=True)
        self._listeners = []
        self._lock = threading.Lock()
        self._thread = None
        self._stop = threading.Event()
        self.error = None
        self.opened = 0  # how many times the device stream was opened (tests check it stays 1)
        self.frames = 0  # frames read since start
        self.last_level = 0.0

    @staticmethod
    def _real_stream(default=False):
        import sounddevice as sd
        from . import micpick
        return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=FRAME, device=None if default else micpick.device_index())

    def start(self):
        if self._thread:
            return self
        self._stop.clear()
        self._thread = threading.Thread(target=self._run, daemon=True, name="shared-mic")
        self._thread.start()
        return self

    def close(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _run(self):
        while not self._stop.is_set():
            try:
                self._read_forever()
                return
            except Exception as err:
                if self.frames == 0 and self.fallback_stream is not None and not self._stop.is_set():
                    # self-recovery, ONE different try: the chosen microphone did not open, use the Windows default one
                    print(f"(Microphone: the chosen one would not start ({err}). Trying the Windows default microphone.)")
                    self._open_stream, self.fallback_stream = self.fallback_stream, None
                    continue
                if self.recover and self.frames and not self._stop.is_set():
                    if not self.lost:
                        self.lost = True
                        print(f"(I lost the microphone ({err}). Plug it back in; I am waiting for it.)")
                    self._stop.wait(self.RETRY_SECONDS)
                    self._reset_audio()
                    continue
                self.error = err  # no mic at all: every listener gets this error instead of hanging
                print(f"(Microphone stopped: {err}. Check Settings > System > Sound > Input, or run .\\run.ps1 -Mode mic.)")
                return

    def _reset_audio(self):
        """Make the sound library look at the devices again (it keeps the old list after a replug or sleep)."""
        try:
            import sounddevice as sd
            sd._terminate()
            sd._initialize()
        except Exception:
            pass

    def _read_forever(self):
        self.opened += 1
        with self._open_stream() as stream:
            while not self._stop.is_set():
                block, _ = stream.read(FRAME)
                frame = np.asarray(block, dtype=np.float32).reshape(-1)
                self.frames += 1
                if self.lost:
                    self.lost = False
                    print("(The microphone is back.)")
                look.now.mic = float(np.sqrt(np.mean(frame ** 2)))
                self.last_level = 0.9 * self.last_level + 0.1 * float(np.sqrt(np.mean(frame ** 2)))  # smoothed loudness, for the start-up line
                with self._lock:
                    listeners = list(self._listeners)
                for q in listeners:
                    q.put(frame)

    def listen(self, dtype="float32"):
        """A context manager that looks like a sounddevice stream: `with mic.listen() as s: block, _ = s.read(512)`.
        dtype "int16" gives the same audio as whole numbers (what openWakeWord wants)."""
        self.start()
        return _Listener(self, dtype)

    # same call shape as bargein.MicBarge(open_stream=...) expects
    def stream(self):
        return self.listen()

    def _add(self, q):
        with self._lock:
            self._listeners.append(q)

    def _remove(self, q):
        with self._lock:
            if q in self._listeners:
                self._listeners.remove(q)


class _Listener:
    def __init__(self, mic, dtype):
        self.mic, self.dtype = mic, dtype
        self.q = queue.Queue()
        self.pending = np.zeros(0, dtype=np.float32)

    def __enter__(self):
        self.mic._add(self.q)
        return self

    def __exit__(self, *exc):
        self.mic._remove(self.q)
        return False

    def read(self, n):
        while len(self.pending) < n:
            if self.mic.error is not None:
                raise RuntimeError(f"microphone stopped: {self.mic.error}")
            try:
                self.pending = np.concatenate([self.pending, self.q.get(timeout=READ_TIMEOUT)])
            except queue.Empty:
                if self.mic.recover and self.mic.error is None and not self.mic._stop.is_set():
                    continue  # waiting for the mic to come back
                raise RuntimeError("no audio from the microphone for 2 seconds") from None
        block, self.pending = self.pending[:n], self.pending[n:]
        if self.dtype == "int16":
            block = np.clip(block * 32768.0, -32768, 32767).astype(np.int16)
        return block.reshape(-1, 1), False
