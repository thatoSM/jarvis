"""Speech-to-text: faster-whisper on the CPU (int8) by default; the GPU is opt-in (WHISPER_DEVICE=cuda)."""
import os
import sys

import numpy as np

from .config import WHISPER_DEVICE, WHISPER_MODEL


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
    last_words = ()  # [(word, probability)] of the last transcribe(); empty unless want_words

    def transcribe(self, audio: np.ndarray) -> str:
        # vad_filter drops silence so Whisper doesn't hallucinate text from quiet audio
        segments, _ = self.model.transcribe(audio, language="en", vad_filter=True, word_timestamps=self.want_words)
        segments = list(segments)
        self.last_words = [(w.word, w.probability) for s in segments for w in (s.words or [])] if self.want_words else []
        return " ".join(s.text.strip() for s in segments).strip()

    def caption_words(self):
        """last_words as caption Words (each with its confidence), or None when we have none."""
        from .captions import words_from_pairs
        return words_from_pairs(self.last_words) or None
