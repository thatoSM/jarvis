"""Speech-to-text: faster-whisper on the CPU (int8) by default; the GPU is opt-in (WHISPER_DEVICE=cuda)."""
import os
import sys

import numpy as np

from . import config, followup, guard
from .config import WHISPER_BEAM, WHISPER_DEVICE, WHISPER_MODEL


def _add_nvidia_dll_dirs():
    # pip's nvidia-* wheels put cuBLAS/cuDNN DLLs inside site-packages;
    # Windows won't find them unless we add those folders explicitly.
    if sys.platform != "win32":
        return
    for path in sys.path:
        nvidia = os.path.join(path, "nvidia")
        if os.path.isdir(nvidia):
            for pkg in os.listdir(nvidia):
                bin_dir = os.path.join(nvidia, pkg, "bin")
                if os.path.isdir(bin_dir):
                    os.add_dll_directory(bin_dir)
                    os.environ["PATH"] = bin_dir + os.pathsep + os.environ["PATH"]


class Transcriber:
    last = None  # the Heard of the most recent call

    def __init__(self):
        from faster_whisper import WhisperModel

        if WHISPER_DEVICE != "cuda":
            # CPU int8 is the default: no GPU heat in an airflow-limited case, and small.en is still fast enough
            self.model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
            self.device = "CPU"
            return
        _add_nvidia_dll_dirs()
        silence = np.zeros(16000, dtype=np.float32)
        try:
            # int8_float16 keeps VRAM low on a 6GB card
            self.model = WhisperModel(WHISPER_MODEL, device="cuda", compute_type="int8_float16")
            # Missing CUDA DLLs often only fail on first use, so test it now.
            list(self.model.transcribe(silence)[0])
            self.device = "GPU"
        except Exception as err:
            print(f"(GPU unavailable: {err}\n using CPU instead, slower but works)")
            self.model = WhisperModel(WHISPER_MODEL, device="cpu", compute_type="int8")
            self.device = "CPU"

    # main.py sets want_words=True when live captions are on: Whisper then also reports how sure it was of each word
    want_words = False
    last_words = ()  # [(word, probability)] of the last transcribe; empty unless want_words

    def caption_words(self):
        """last_words as caption Words (each with its confidence), or None when we have none."""
        from .captions import words_from_pairs
        return words_from_pairs(self.last_words) or None

    def transcribe_checked(self, audio: np.ndarray) -> guard.Heard:
        """Whisper plus the trust rules in guard.py. vad_filter drops silence; the no_speech / log-probability /
        compression numbers Whisper gives each segment decide whether to believe it."""
        peak = followup.peak_level(audio) if len(audio) else 0.0
        if len(audio) == 0 or peak < config.MIN_PEAK_LEVEL:
            self.last = guard.Heard(reason="too_quiet" if len(audio) else "empty")
            return self.last
        segments, info = self.model.transcribe(
            audio, language="en", vad_filter=True, beam_size=WHISPER_BEAM, without_timestamps=not self.want_words, word_timestamps=self.want_words,  # WHY beam 1: beam 5 is the slowest part of the wait on a CPU
            condition_on_previous_text=False,  # False: one bad guess must not poison the next sentence
            no_speech_threshold=config.NO_SPEECH_MAX, log_prob_threshold=config.LOGPROB_MIN)
        segments = list(segments)
        self.last_words = [(w.word, w.probability) for s in segments for w in (s.words or [])] if self.want_words else []
        segs = [{"text": s.text, "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob,
                 "compression_ratio": s.compression_ratio} for s in segments]
        voiced = getattr(info, "duration_after_vad", None)
        self.last = guard.judge(segs, speech_seconds=voiced, peak_level=peak)
        if not self.last.ok and self.last.reason not in ("empty", "too_quiet"):
            print(f"[hear] dropped ({self.last.reason}): {self.last.text!r}")  # visible so you can see what the filter caught
        return self.last

    def transcribe(self, audio: np.ndarray) -> str:
        """Text only; "" when the guard rejected it (see transcribe_checked for why)."""
        heard = self.transcribe_checked(audio)
        return heard.text if heard.ok else ""

    def warm(self):
        """Run once on silence at start-up: the first real request is otherwise slower than all later ones."""
        try:
            self.model.transcribe(np.zeros(16000, dtype=np.float32), language="en", beam_size=WHISPER_BEAM, without_timestamps=True)
        except Exception as err:
            print(f"(Whisper warm-up skipped: {err})")
