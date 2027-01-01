"""Speech-to-text: faster-whisper large-v3-turbo on the GPU (int8_float16); small.en on the CPU when the GPU is missing, full or hot."""
import os
import sys

import numpy as np

from . import config, identity, games, followup, guard, packs, words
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
    model = None  # the model in use (GPU one when the GPU is allowed, else the CPU one)
    device = "CPU"
    model_name = ""
    beam = None  # None = WHISPER_BEAM
    _cpu_model = None  # the CPU safety-net model, loaded the first time it is needed
    _spotter = None  # the small model that only listens for a stop
    _gpu_model = None  # kept while the GPU is too hot, so it can come back without reloading
    _checked_at = 0.0
    HEAT_CHECK_SECONDS = 20  # nvidia-smi takes ~50 ms: ask at most this often, not on every sentence
    COOL_MARGIN_C = 5  # the GPU is used again only when this far under the limit (no flip-flopping at 80 C)

    def __init__(self):
        from faster_whisper import WhisperModel

        self._WhisperModel = WhisperModel
        Transcriber.current = self  # so games.tick can take the graphics card back
        self._freed = False
        use_gpu, why = self._gpu_allowed()
        if use_gpu:
            _add_nvidia_dll_dirs()
            try:
                # int8_float16 keeps VRAM low on a 6GB card
                self.model = WhisperModel(WHISPER_MODEL, device="cuda", compute_type=config.WHISPER_COMPUTE)
                # Missing CUDA DLLs often only fail on first use, so test it now.
                list(self.model.transcribe(np.zeros(16000, dtype=np.float32))[0])
                self.device, self.model_name = "GPU", WHISPER_MODEL
                self._gpu_model = self.model
                self._report("GPU loaded", f"{WHISPER_MODEL} on the GPU ({config.WHISPER_COMPUTE})")
                return
            except Exception as err:
                why = f"GPU unavailable: {err}"
                self.model = None
        if why:
            print(f"({why}\n using the CPU model instead, slower but works)")
        elif WHISPER_DEVICE == "cpu":
            why = "WHISPER_DEVICE=cpu"
        self.model_name = self._cpu_name()
        self.model = self._cpu_model = WhisperModel(self.model_name, device="cpu", compute_type="int8")
        self.device, self.beam = "CPU", config.WHISPER_CPU_BEAM
        self._report("CPU fallback", f"{self.model_name} on the CPU because: {why or 'no reason given'}")

    @staticmethod
    def _report(kind, text):
        """One line in the log (autostart.log) and in data/whisper-status.txt, so doctor can say what really loaded."""
        import time
        line = f"[whisper] {text}"
        print(line)
        try:
            config.WHISPER_STATUS_FILE.parent.mkdir(parents=True, exist_ok=True)
            config.WHISPER_STATUS_FILE.write_text(f"{kind}|{text}|{time.strftime('%Y-%m-%d %H:%M:%S')}\n", encoding="utf-8")
        except OSError:
            pass  # a status note must never stop Jarvis starting

    @staticmethod
    def _cpu_name():
        # an explicit WHISPER_DEVICE=cpu keeps honouring WHISPER_MODEL (e.g. base.en); otherwise the small safety-net model
        return (os.getenv("WHISPER_MODEL") or config.WHISPER_CPU_MODEL) if WHISPER_DEVICE == "cpu" else config.WHISPER_CPU_MODEL

    @staticmethod
    def _gpu_allowed():
        """(True, "") if the big model may load on the GPU now, else (False, why) - why is "" when CPU was simply asked for."""
        if WHISPER_DEVICE == "cpu":
            return False, ""
        if sys.platform == "win32" and WHISPER_DEVICE == "auto" and not packs.cuda_installed():
            return False, "The graphics card files are not installed (they come with the Offline pack)"
        from . import gpu
        info = gpu.read()
        if info is None:
            # "cuda" keeps the old behaviour (try anyway: nvidia-smi can be missing while CUDA works); "auto" needs a GPU we can see
            return (True, "") if WHISPER_DEVICE == "cuda" else (False, "No NVIDIA GPU found by nvidia-smi")
        if info.temp_c >= config.GPU_WARN_C:
            return False, f"GPU is at {info.temp_c} C, over the {config.GPU_WARN_C} C limit"
        free = info.total_mb - info.used_mb
        if free < config.WHISPER_VRAM_MB:
            return False, f"Only {free} MB of VRAM free, {config.WHISPER_MODEL} needs about {config.WHISPER_VRAM_MB} MB (close other GPU programs)"
        return True, ""

    def free_gpu(self):
        """A game is running: hear on the CPU and let go of the video memory."""
        if self._gpu_model is None:
            return
        if self._cpu_model is None:
            self._cpu_model = self._WhisperModel(self._cpu_name(), device="cpu", compute_type="int8")
        self.model, self.beam, self.device, self.model_name = self._cpu_model, config.WHISPER_CPU_BEAM, "CPU", self._cpu_name()
        self._gpu_model, self._freed = None, True  # a sentence being heard right now keeps its own reference until it ends
        self._report("CPU fallback", f"{self.model_name} on the CPU because: a full-screen game is running")

    def take_gpu(self):
        if not self._freed or not self._gpu_allowed()[0]:
            return
        try:
            model = self._WhisperModel(WHISPER_MODEL, device="cuda", compute_type=config.WHISPER_COMPUTE)
        except Exception as err:
            print(f"(Whisper stays on the CPU: {err})")
            return
        self._gpu_model = self.model = model
        self.beam, self.device, self.model_name, self._freed = None, "GPU", WHISPER_MODEL, False
        self._report("GPU loaded", f"{WHISPER_MODEL} back on the GPU (the game has closed)")

    def _choose_model(self):
        """The model for this transcribe call. While on the GPU, re-check the temperature now and then and drop to the
        CPU model when it is over the limit, then come back once it has cooled."""
        import time

        if self._gpu_model is None or WHISPER_DEVICE == "cpu":
            return self.model, self.beam
        now = time.monotonic()
        if now - self._checked_at >= self.HEAT_CHECK_SECONDS:
            self._checked_at = now
            from . import gpu
            info = gpu.read()
            if info is not None:
                limit = config.GPU_WARN_C - (self.COOL_MARGIN_C if self.device == "CPU" else 0)
                gaming = games.running()
                hot = info.temp_c >= limit or gaming  # a game gets the whole card
                why = "a full-screen game is running" if gaming else f"the GPU is at {info.temp_c} C"
                if hot and self.device == "GPU":
                    print(f"(using the CPU model {self._cpu_name()} because {why})")
                    if self._cpu_model is None:
                        self._cpu_model = self._WhisperModel(self._cpu_name(), device="cpu", compute_type="int8")
                    self.device, self.model_name = "CPU", self._cpu_name()
                    self._report("CPU fallback", f"{self.model_name} on the CPU because: {why}")
                elif not hot and self.device == "CPU":
                    print(f"(back to {WHISPER_MODEL} on the GPU, {info.temp_c} C)")
                    self.device, self.model_name = "GPU", WHISPER_MODEL
                    self._report("GPU loaded", f"{WHISPER_MODEL} back on the GPU ({info.temp_c} C, no game)")
        if self.device == "GPU":
            return self._gpu_model, None
        return self._cpu_model, config.WHISPER_CPU_BEAM

    # main.py sets want_words=True when live captions are on: Whisper then also reports how sure it was of each word
    want_words = False
    last_words = ()  # [(word, probability)] of the last transcribe; empty unless want_words

    def caption_words(self):
        """last_words as caption Words (each with its confidence), or None when we have none."""
        from .captions import words_from_pairs
        return words_from_pairs(self.last_words) or None

    def transcribe_plain(self, audio: np.ndarray) -> str:
        """For "did they say Jarvis?" checks. WHY no "Jarvis" hotword: it makes Whisper write "Hey Jarvis" for "Hey Travis"."""
        others = ", ".join(w.strip() for w in config.WHISPER_HOTWORDS.split(",") if w.strip().lower() not in ("jarvis", identity.name().lower()))
        heard = self._hear(audio, others, quiet=True)  # not yet meant for him: never printed or logged
        return heard.text if heard.ok else ""

    def transcribe_told(self, audio: np.ndarray) -> str:
        """Only for "<name>, stop" under other talk (jarvis/wordstop.py): the caller still needs both words to act.
        WHY its own small model and one guess: the big one took 3.7 s a look on a GTX 1660 SUPER, too late to stop him."""
        if self._spotter is None:
            gpu = self.device == "GPU"
            self._spotter = self._WhisperModel("small.en", device="cuda" if gpu else "cpu",
                                               compute_type=config.WHISPER_COMPUTE if gpu else "int8")
        segments, _info = self._spotter.transcribe(audio, language="en", beam_size=1, vad_filter=True, without_timestamps=True,
                                                   condition_on_previous_text=False, hotwords=f"Hey {identity.name()}, stop.",
                                                   temperature=0.0)  # no second tries: on doubtful sound they cost seconds, and the next look is due anyway
        return " ".join(s.text.strip() for s in segments)

    def transcribe_checked(self, audio: np.ndarray) -> guard.Heard:
        """Whisper plus the trust rules in guard.py. vad_filter drops silence; the no_speech / log-probability /
        compression numbers Whisper gives each segment decide whether to believe it."""
        return self._hear(audio, words.hotwords(config.WHISPER_HOTWORDS))

    def _hear(self, audio, hotwords, quiet=False) -> guard.Heard:
        peak = followup.peak_level(audio) if len(audio) else 0.0
        if len(audio) == 0 or peak < config.MIN_PEAK_LEVEL:
            self.last = guard.Heard(reason="too_quiet" if len(audio) else "empty")
            return self.last
        model, beam = self._choose_model()
        extra = {}
        if hotwords:
            extra["hotwords"] = hotwords  # WHY: nudges "Hey Travis" towards "Hey Jarvis" without forcing it
        if config.WHISPER_PROMPT:
            extra["initial_prompt"] = config.WHISPER_PROMPT
        def run(model, beam):
            segments, info = model.transcribe(
                audio, language="en", vad_filter=True, beam_size=beam or WHISPER_BEAM, without_timestamps=not self.want_words, word_timestamps=self.want_words,
                condition_on_previous_text=False,  # False: one bad guess must not poison the next sentence
                no_speech_threshold=config.NO_SPEECH_MAX, log_prob_threshold=config.LOGPROB_MIN, **extra)
            return list(segments), info

        try:
            segments, info = run(model, beam)
        except RuntimeError as err:
            if "out of memory" not in str(err).lower() or self.device != "GPU":
                raise
            # WHY: a game or another model took the video memory: finish this request on the CPU instead of failing it
            print("(The graphics card is full: hearing on the CPU for now.)")
            if self._cpu_model is None:
                self._cpu_model = self._WhisperModel(self._cpu_name(), device="cpu", compute_type="int8")
            self.device, self.model_name = "CPU", self._cpu_name()
            segments, info = run(self._cpu_model, config.WHISPER_CPU_BEAM)
        self.last_words = [(w.word, w.probability) for s in segments for w in (s.words or [])] if self.want_words else []
        segs = [{"text": s.text, "avg_logprob": s.avg_logprob, "no_speech_prob": s.no_speech_prob,
                 "compression_ratio": s.compression_ratio} for s in segments]
        voiced = getattr(info, "duration_after_vad", None)
        self.last = guard.judge(segs, speech_seconds=voiced, peak_level=peak)
        self.last.text = identity.heard(self.last.text)  # your name for him becomes the one the code knows
        if not quiet and not self.last.ok and self.last.reason not in ("empty", "too_quiet"):
            print(f"[hear] dropped ({self.last.reason}): {self.last.text!r}")  # visible so you can see what the filter caught
        return self.last

    def transcribe(self, audio: np.ndarray) -> str:
        """Text only; "" when the guard rejected it (see transcribe_checked for why)."""
        heard = self.transcribe_checked(audio)
        return heard.text if heard.ok else ""

    def transcribe_answer(self, audio: np.ndarray) -> str:
        """A yes or no. WHY not transcribe(): its voice filter and "too short" rule threw a one-word answer away, or Whisper
        filled the near-empty clip with "Thank you". No hotwords on purpose: nothing may push a cough towards "yes"."""
        if not len(audio):
            return ""
        quiet = np.zeros(8000, dtype=np.float32)  # half a second on each side: a lone word is read far better
        model, beam = self._choose_model()
        segments, _info = model.transcribe(np.concatenate([quiet, audio.astype(np.float32), quiet]), language="en", vad_filter=False,
                                           beam_size=beam or WHISPER_BEAM, without_timestamps=True, condition_on_previous_text=False,
                                           no_speech_threshold=None, log_prob_threshold=None)
        text = " ".join(s.text.strip() for s in segments).strip()
        print(f"[answer] heard {text!r}")
        return "" if guard.is_hallucination(text) else text

    def warm(self):
        """Run once on silence at start-up: the first real request is otherwise slower than all later ones."""
        try:
            self.model.transcribe(np.zeros(16000, dtype=np.float32), language="en", beam_size=self.beam or WHISPER_BEAM, without_timestamps=True)
        except Exception as err:
            print(f"(Whisper warm-up skipped: {err})")
