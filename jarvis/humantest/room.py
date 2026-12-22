"""The fake room: a microphone that plays audio, and speakers that feed back into that microphone.

  background (TV, music, kitchen, silence)  +  a person talking  +  Jarvis's own voice coming back as an echo
                                    = what the real pipeline "hears" through room.stream()

Time in here is the number of microphone samples handed out so far ("room time"). It is tied to the wall clock at
`speed` x (1.0 = real time, which conversations need: Whisper really takes seconds, and the echo logic uses the real
clock). Long noise-only runs may use a bigger speed because nobody is waiting for an answer."""
import threading
import time

import numpy as np

from . import audio

FRAME = 512


class ArrayBed:
    """A background that loops a prepared array."""

    def __init__(self, samples):
        self.samples = np.asarray(samples, dtype=np.float32)

    def get(self, start, n):
        return self.samples[np.arange(start, start + n) % len(self.samples)]


class LazyBed:
    """A background made one segment at a time (so an hour of noise never sits in memory).
    `make(index) -> float32 array` of segment_seconds; every segment is different (the seed is its index).
    Making TV speech takes real time, and the microphone thread must never wait for it (the voice loop would see
    "no audio for 2 seconds"), so segments are made by a helper thread a few segments ahead. If it ever falls behind,
    that stretch is quiet and `starved` counts it (the report says so: it would make the noise run too easy)."""

    AHEAD = 3

    def __init__(self, make, segment_seconds=30.0):
        self.make, self.size, self.segments, self.starved = make, int(segment_seconds * audio.RATE), {}, 0
        self.lock = threading.Lock()
        self.wanted = set()
        self.thread = None

    def _worker(self):
        while True:
            with self.lock:
                todo = sorted(i for i in self.wanted if i not in self.segments)
                if not todo:
                    self.thread = None
                    return
                index = todo[0]
            seg = self.make(index)
            with self.lock:
                self.segments[index] = seg
                self.wanted.discard(index)
                for old in [k for k in self.segments if k < index - 3]:
                    del self.segments[old]

    def want(self, index, count):
        with self.lock:
            self.wanted.update(i for i in range(index, index + count) if i not in self.segments)
            if self.wanted and self.thread is None:
                self.thread = threading.Thread(target=self._worker, daemon=True, name="bed-maker")
                self.thread.start()

    def warm(self, count=2):
        """Make the first segments now, before the scenario starts (nobody is waiting on the microphone yet)."""
        for i in range(count):
            if i not in self.segments:
                self.segments[i] = self.make(i)

    def get(self, start, n):
        out = np.zeros(n, dtype=np.float32)
        pos = 0
        while pos < n:
            index, offset = divmod(start + pos, self.size)
            take = min(n - pos, self.size - offset)
            self.want(index, self.AHEAD)
            seg = self.segments.get(index)
            if seg is None:
                self.starved += 1
            elif len(seg) >= offset + take:
                out[pos:pos + take] = seg[offset:offset + take]
            pos += take
        return out


class Room:
    """echo_gain 0.006 is MEASURED on the owner's PC (tests/barge_log_fixture.txt: mic 0.0005 while the speaker plays at 0.09).
    Louder speakers or a mic closer to them are tested by scenarios that raise it (Scenario.echo)."""

    def __init__(self, bed=None, speed=1.0, echo_gain=0.006, echo_delay=0.05, floor=0.0008, seed=1):
        self.rng = np.random.default_rng(seed)
        self.bed, self.bed_origin = bed, 0
        self.echo_gain, self.echo_delay = echo_gain, int(echo_delay * audio.RATE)
        self.floor = floor
        self.pos = 0  # samples handed to the microphone so far
        self.lock = threading.Lock()
        self.users = []  # [start_sample, samples, label]
        self.jarvis = []  # [start_sample, samples, stopped_at_sample or None]
        self.user_log, self.jarvis_log = [], []  # (label, start_s, end_s) / (start_s, end_s) for the report
        self.set_speed(speed)

    @property
    def now(self):
        return self.pos / audio.RATE

    def set_speed(self, speed):
        self.speed, self._wall0, self._pos0 = float(speed), time.monotonic(), self.pos

    def wait_until(self, room_seconds, timeout=None):
        """Block until room time reaches `room_seconds` (the microphone thread moves it)."""
        limit = time.monotonic() + (timeout if timeout is not None else (room_seconds - self.now) / self.speed + 30)
        while self.now < room_seconds:
            if time.monotonic() > limit:
                raise TimeoutError(f"room time stuck at {self.now:.1f}s (waiting for {room_seconds:.1f}s): is the microphone thread alive?")
            time.sleep(0.003)

    def sleep(self, seconds):
        self.wait_until(self.now + seconds)

    def set_bed(self, bed):
        with self.lock:
            self.bed, self.bed_origin = bed, self.pos

    def play_user(self, samples, label=""):
        """A person starts talking now. Returns the room time when they finish."""
        with self.lock:
            start = self.pos
            self.users.append([start, np.asarray(samples, dtype=np.float32), label])
            end = (start + len(samples)) / audio.RATE
            self.user_log.append((label, start / audio.RATE, end))
        return end

    def play_jarvis(self, samples_16k):
        with self.lock:
            start = self.pos
            self.jarvis.append([start + self.echo_delay, np.asarray(samples_16k, dtype=np.float32) * self.echo_gain, None])
            end = (start + len(samples_16k)) / audio.RATE
            self.jarvis_log.append((start / audio.RATE, end))
        return end

    def stop_jarvis(self):
        with self.lock:
            for item in self.jarvis:
                if item[2] is None:
                    item[2] = self.pos
            if self.jarvis_log:
                start, end = self.jarvis_log[-1]
                self.jarvis_log[-1] = (start, min(end, self.now))

    def jarvis_active(self):
        with self.lock:
            return any(s + len(x) > self.pos and (stop is None or stop > self.pos) and s <= self.pos + audio.RATE // 10
                       for s, x, stop in self.jarvis)

    def jarvis_playing_at(self, seconds, slack=0.0):
        return any(a - slack <= seconds <= b + slack for a, b in self.jarvis_log)

    def user_active_at(self, seconds, slack=0.0):
        return any(a - slack <= seconds <= b + slack for _, a, b in self.user_log)

    def _frame(self, p, n):
        frame = self.rng.standard_normal(n).astype(np.float32) * self.floor
        if self.bed is not None:
            frame += self.bed.get(p - self.bed_origin, n)
        for start, x, _label in self.users:
            if start < p + n and start + len(x) > p:
                a, b = max(p, start), min(p + n, start + len(x))
                frame[a - p:b - p] += x[a - start:b - start]
        for start, x, stop in self.jarvis:
            if start < p + n and start + len(x) > p:
                a, b = max(p, start), min(p + n, start + len(x), stop if stop is not None else p + n)
                if b > a:
                    frame[a - p:b - p] += x[a - start:b - start]
        return frame

    def stream(self):
        room = self

        class Stream:
            def __enter__(self):
                return self

            def __exit__(self, *exc):
                return False

            def read(self, n):
                with room.lock:
                    p = room.pos
                    frame = room._frame(p, n)
                    room.pos = p + n
                    # forget finished overlays so an hour-long run stays small
                    room.users = [u for u in room.users if u[0] + len(u[1]) > p - audio.RATE]
                    room.jarvis = [j for j in room.jarvis if j[0] + len(j[1]) > p - audio.RATE]
                delay = room._wall0 + (room.pos - room._pos0) / audio.RATE / room.speed - time.monotonic()
                if delay > 0:
                    time.sleep(delay)
                return np.clip(frame, -1.0, 1.0).reshape(-1, 1), False

        return Stream()


class FakeSd:
    """Stands in for `sounddevice` inside jarvis.tts: Jarvis's speech goes into the room instead of the speakers."""

    def __init__(self, room):
        self.room, self.end, self.stopped = room, 0.0, True

    def play(self, samples, rate):
        x = audio.to_16k(np.asarray(samples), rate)
        self.end, self.stopped = self.room.play_jarvis(x), False

    def wait(self):
        give_up = time.monotonic() + 120  # never hang the whole test if the microphone thread died
        while not self.stopped and self.room.now < self.end and time.monotonic() < give_up:
            time.sleep(0.003)

    def stop(self):
        if not self.stopped:
            self.stopped = True
            self.room.stop_jarvis()
