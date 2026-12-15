"""Barge-in: talk over Jarvis and he stops at once (use with --wake --barge-in).

While he speaks, the microphone stays open. The hard part is that the mic also hears Jarvis
himself, and silero-vad calls his voice "speech". So a frame only counts as YOU talking when
  1. the voice detector is sure (BARGE_VAD), and
  2. the mic is clearly louder than his own echo. The echo is learned while he talks:
     mic loudness / speaker loudness is measured every frame, and its median is the "coupling".
     Your voice must beat BARGE_ECHO_MARGIN x coupling x what the speakers are playing, and
  3. it lasts BARGE_MIN_MS, so a cough or a door slam does not interrupt him. The frames need not be
     back to back: normal speech has tiny dips, so it counts voiced frames in a short sliding window.
Headphones remove the echo problem completely."""
import math
import statistics
import threading
import time
from collections import deque

from . import config, confirm

SAMPLE_RATE = 16000
BLOCK = 512  # one silero-vad window (32 ms)
FRAME_SECONDS = BLOCK / SAMPLE_RATE
FLOOR_RMS = 0.01  # speakers quieter than this count as "not playing" (used for echo learning only)
WINDOW_EXTRA = 4  # the window is min_frames + this long: 8 voiced frames within 12 (about 380 ms)
WARMUP_FRAMES = 8  # frames used to learn the echo before we may interrupt (about 250 ms)
KEEP_FRAMES = 40  # about 1.3 s of audio kept so the start of what you said is not lost
PRE_ROLL_FRAMES = 3  # frames kept from before your first voiced frame (the start of a word is soft)


class BargeInDetector:
    """Decides frame by frame whether the user is talking over Jarvis. Pure logic: easy to test."""

    def __init__(self, vad_threshold=None, min_ms=None, echo_margin=None, min_level=None):
        self.vad_threshold = config.BARGE_VAD if vad_threshold is None else vad_threshold
        self.min_frames = max(1, math.ceil((config.BARGE_MIN_MS if min_ms is None else min_ms) / 1000 / FRAME_SECONDS))
        self.echo_margin = config.BARGE_ECHO_MARGIN if echo_margin is None else echo_margin
        # WHY: a quiet mic gives you 0.005-0.01 while talking; the old fixed 0.01 floor hid most of your frames
        self.min_level = config.BARGE_MIN_LEVEL if min_level is None else min_level
        self.window = self.min_frames + WINDOW_EXTRA
        self.reset()

    def reset(self):
        self.recent = deque(maxlen=self.window)  # 1 = this frame looked like the user
        self.run = 0  # how many of the recent frames look like the user
        self.frames_since_onset = 0  # how many frames ago the first of those was
        self.last = None
        self.ratios = deque(maxlen=64)  # recent mic loudness / speaker loudness

    def feed(self, mic_rms: float, speech_prob: float, playback_rms: float) -> bool:
        coupling = statistics.median(self.ratios) if self.ratios else 0.0
        warm = len(self.ratios) >= WARMUP_FRAMES or playback_rms <= FLOOR_RMS
        need = max(self.min_level, self.echo_margin * coupling * playback_rms)  # the level your voice must beat
        louder_than_echo = mic_rms > need
        is_you = warm and speech_prob >= self.vad_threshold and louder_than_echo
        # WHY skip your frames: otherwise your own voice slowly raises the "echo" estimate and you stop being loud enough
        if playback_rms > FLOOR_RMS and not is_you:
            self.ratios.append(mic_rms / playback_rms)
        coupling = statistics.median(self.ratios) if self.ratios else 0.0
        # WHY a window, not "in a row": one quiet frame between two words used to reset the count to 0
        self.recent.append(1 if is_you else 0)
        self.run = sum(self.recent)
        self.frames_since_onset = len(self.recent) - self.recent.index(1) if self.run else 0
        # kept for BARGE_DEBUG: the numbers behind this frame's decision
        self.last = {"vad": speech_prob, "mic": mic_rms, "echo": coupling * playback_rms, "need": need,
                     "play": playback_rms, "coupling": coupling, "warm": warm, "run": self.run}
        return self.run >= self.min_frames


def debug_line(d, vad_threshold, min_frames) -> str:
    """One compact, pasteable line. Reading it: a frame counts as you when vad >= vad_min AND mic > need
    (need = margin x echo, never below BARGE_MIN_LEVEL); run = such frames among the last few, must reach min."""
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
        self.answer_prefix = []  # your answer to a yes/no question, when you gave it over his voice
        self._answered = False
        self.stop_seconds = None
        self._stop = threading.Event()
        self._thread = None

    @staticmethod
    def _real_stream():
        import sounddevice as sd
        return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=BLOCK)

    def start(self, speaker):
        self.interrupted, self.captured, self.answer_prefix, self._answered, self.stop_seconds = False, [], [], False, None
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
        """Owns the mic while he talks. Two jobs:
        - normal: you talk over him -> he stops, `interrupted` is set, your words are in `captured`.
        - while he asks a yes/no question: talking over the question IS the answer. He stops asking, `interrupted` is NOT
          set (the reply carries on), and your words wait in `answer_prefix` for the confirmer to finish recording.
          After that, or once he stops speaking, this thread lets go of the mic so the confirmer is its only reader."""
        if self.debug:
            self.log(f"[barge] debug on: need = {self.detector.echo_margin} x learned echo (never below {self.detector.min_level}); "
                     f"vad_min={self.detector.vad_threshold}; min_frames={self.detector.min_frames}. Lines appear only while he talks.")
        try:
            while not self._stop.is_set():
                asking = confirm.is_asking()
                if not asking:
                    self._answered = False
                if asking and (self._answered or not speaker.is_speaking()):
                    self.detector.reset()
                    self._stop.wait(0.02)  # no stream open here: the confirmer is using the mic
                    continue
                if self._watch_stream(speaker) == "interrupted":
                    return
        except Exception as err:  # no mic etc.: Jarvis keeps talking, barge-in just doesn't work
            print(f"(Barge-in off: {err})")

    def take_answer_prefix(self):
        """Audio of you answering over his question (empty if you did not). The confirmer calls this after the question."""
        prefix, self.answer_prefix = self.answer_prefix, []
        return prefix

    def _watch_stream(self, speaker):
        """Read the mic until stopped, you interrupt, or the question state changes. Returns "interrupted", "answered" or None."""
        recent, onset = deque(maxlen=KEEP_FRAMES), None
        cues = getattr(speaker, "cues", None)
        with self._open_stream() as stream:
            while not self._stop.is_set():
                asking = confirm.is_asking()
                if asking and (self._answered or not speaker.is_speaking()):
                    return None  # close the stream: the confirmer reads the mic now
                block, _ = stream.read(BLOCK)
                frame = block.flatten()
                # not speaking = nothing to interrupt. The thinking hum is "ours" too: it is not you, and it ends at his first word.
                if not speaker.is_speaking() or (getattr(cues, "thinking", False) is True):
                    self.detector.reset()
                    recent.clear()
                    onset = None
                    continue
                recent.append(frame)
                fired = self.detector.feed(rms(frame), float(self.vad.process(frame)), speaker.playback_rms())
                if self.debug:
                    self.log(debug_line(self.detector.last, self.detector.vad_threshold, self.detector.min_frames))
                if self.detector.run == 0:
                    onset = None
                elif onset is None:
                    onset = self.clock()  # first frame of a possible interruption
                if fired:
                    self.stop_seconds = self.clock() - (onset or self.clock())
                    # WHY trim: the older frames are only his own echo, which Whisper would write down as part of your request
                    keep = self.detector.frames_since_onset + PRE_ROLL_FRAMES
                    captured = list(recent)[-keep:]
                    if asking:  # you are answering his question: stop asking, but the reply goes on
                        self.answer_prefix, self._answered = captured, True
                        speaker.interrupt()
                        return "answered"
                    self.captured = captured
                    # WHY flag first: the reply thread checks it before queueing each sentence. Set after
                    # speaker.interrupt(), a sentence slipped in between and played over you.
                    self.interrupted = True
                    speaker.interrupt()
                    return "interrupted"
        return None
