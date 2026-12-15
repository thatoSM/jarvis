"""Barge-in: talk over Jarvis and he stops at once (use with --wake --barge-in).

While he speaks, the microphone stays open. The hard part is that the mic also hears Jarvis
himself, and silero-vad calls his voice "speech". So a frame only counts as YOU talking when
  1. the voice detector is sure (BARGE_VAD), and
  2. the mic is clearly louder than his own echo. The echo is learned while he talks:
     mic loudness / speaker loudness is measured every frame, and its median is the "coupling".
     Your voice must beat BARGE_ECHO_MARGIN x coupling x what the speakers are playing, and
  3. it lasts BARGE_MIN_MS, so a cough or a door slam does not interrupt him.
Headphones remove the echo problem completely."""
import math
import statistics
import threading
import time
from collections import deque

from . import config

SAMPLE_RATE = 16000
BLOCK = 512  # one silero-vad window (32 ms)
FRAME_SECONDS = BLOCK / SAMPLE_RATE
FLOOR_RMS = 0.01  # quieter than this is never speech, whatever the detector says
WARMUP_FRAMES = 8  # frames used to learn the echo before we may interrupt (about 250 ms)
KEEP_FRAMES = 40  # about 1.3 s of audio kept so the start of what you said is not lost


class BargeInDetector:
    """Decides frame by frame whether the user is talking over Jarvis. Pure logic: easy to test."""

    def __init__(self, vad_threshold=None, min_ms=None, echo_margin=None):
        self.vad_threshold = config.BARGE_VAD if vad_threshold is None else vad_threshold
        self.min_frames = max(1, math.ceil((config.BARGE_MIN_MS if min_ms is None else min_ms) / 1000 / FRAME_SECONDS))
        self.echo_margin = config.BARGE_ECHO_MARGIN if echo_margin is None else echo_margin
        self.reset()

    def reset(self):
        self.run = 0  # consecutive frames that look like the user
        self.last = None
        self.ratios = deque(maxlen=64)  # recent mic loudness / speaker loudness

    def feed(self, mic_rms: float, speech_prob: float, playback_rms: float) -> bool:
        if playback_rms > FLOOR_RMS:
            self.ratios.append(mic_rms / playback_rms)
        coupling = statistics.median(self.ratios) if self.ratios else 0.0
        warm = len(self.ratios) >= WARMUP_FRAMES or playback_rms <= FLOOR_RMS
        need = max(FLOOR_RMS, self.echo_margin * coupling * playback_rms)  # the level your voice must beat
        louder_than_echo = mic_rms > need
        if warm and speech_prob >= self.vad_threshold and louder_than_echo:
            self.run += 1
        else:
            self.run = 0
        # kept for BARGE_DEBUG: the numbers behind this frame's decision
        self.last = {"vad": speech_prob, "mic": mic_rms, "echo": coupling * playback_rms, "need": need,
                     "play": playback_rms, "coupling": coupling, "warm": warm, "run": self.run}
        return self.run >= self.min_frames


def debug_line(d, vad_threshold, min_frames) -> str:
    """One compact, pasteable line. Reading it: a frame counts as you when vad >= vad_min AND mic > need
    (need = margin x echo, never below FLOOR_RMS), kept for run >= min frames in a row."""
    return (f"[barge] vad={d['vad']:.2f}/{vad_threshold:.2f} mic={d['mic']:.4f} echo={d['echo']:.4f} need={d['need']:.4f} "
            f"play={d['play']:.4f} coupling={d['coupling']:.2f} warm={'Y' if d['warm'] else 'N'} "
            f"{'LOUD' if d['mic'] > d['need'] else 'quiet'}/{'VOICE' if d['vad'] >= vad_threshold else 'novoice'} run={d['run']}/{min_frames}")


def rms(frame) -> float:
    import numpy as np
    return float(np.sqrt(np.mean(np.asarray(frame, dtype=np.float32) ** 2)))


class MicBarge:
    """Watches the mic in a background thread while Jarvis talks. Use: start(speaker) ... stop().
    After it fires: interrupted is True, captured holds the audio of the interruption (feed it to
    the recorder so your first words are kept) and stop_seconds is how long it took to go quiet."""

    def __init__(self, vad=None, detector=None, open_stream=None, clock=time.perf_counter, debug=None, log=print):
        self.debug = config.BARGE_DEBUG if debug is None else debug
        self.log = log
        self.vad = vad
        self.detector = detector or BargeInDetector()
        self._open_stream = open_stream or self._real_stream
        self.clock = clock
        self.interrupted = False
        self.captured = []
        self.stop_seconds = None
        self._stop = threading.Event()
        self._thread = None

    @staticmethod
    def _real_stream():
        import sounddevice as sd
        return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=BLOCK)

    def start(self, speaker):
        self.interrupted, self.captured, self.stop_seconds = False, [], None
        self._stop.clear()
        if self.vad is None:
            from silero_vad_lite import SileroVAD
            self.vad = SileroVAD(SAMPLE_RATE)  # its own copy: the wake listener's one is used from another thread
        self.vad.reset()
        self.detector.reset()
        self._thread = threading.Thread(target=self._watch, args=(speaker,), daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)
            self._thread = None

    def _watch(self, speaker):
        recent, onset = deque(maxlen=KEEP_FRAMES), None
        if self.debug:
            self.log(f"[barge] debug on: need = {self.detector.echo_margin} x learned echo (never below {FLOOR_RMS}); "
                     f"vad_min={self.detector.vad_threshold}; min_frames={self.detector.min_frames}. Lines appear only while he talks.")
        try:
            with self._open_stream() as stream:
                while not self._stop.is_set():
                    block, _ = stream.read(BLOCK)
                    frame = block.flatten()
                    if not speaker.is_speaking():  # nothing to interrupt: don't learn or trigger on silence
                        self.detector.reset()
                        recent.clear()
                        onset = None
                        continue
                    recent.append(frame)
                    fired = self.detector.feed(rms(frame), float(self.vad.process(frame)), speaker.playback_rms())
                    if self.debug:
                        self.log(debug_line(self.detector.last, self.detector.vad_threshold, self.detector.min_frames))
                    if self.detector.run == 1:
                        onset = self.clock()  # first frame of a possible interruption
                    if fired:
                        speaker.interrupt()
                        self.stop_seconds = self.clock() - (onset or self.clock())
                        self.captured = list(recent)
                        self.interrupted = True
                        return
        except Exception as err:  # no mic etc.: Jarvis keeps talking, barge-in just doesn't work
            print(f"(Barge-in off: {err})")
