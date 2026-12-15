"""Voice engines. Both speak through the same tiny interface that Speaker uses:
    voice.synthesize(text) -> chunks that have .audio_int16_array and .sample_rate
Piper is the default. Kokoro is opt-in (TTS_ENGINE=kokoro) and falls back to Piper if anything about it fails.
Pre-download the Kokoro model:  python -m jarvis.voices"""
import logging
import sys
import warnings
from types import SimpleNamespace

import numpy as np

from . import config

KOKORO_RATE = 24000  # Kokoro always outputs 24 kHz (Piper is 22.05 kHz): Speaker plays each chunk at its own rate


def quiet_startup_warnings():
    """Kokoro's libraries print harmless warnings at startup (HF_TOKEN / unauthenticated downloads, and torch's
    dropout, weight_norm and jit notices). They are about library internals, not about anything you can fix, so hide them."""
    for text in ("HF_TOKEN", "unauthenticated", "dropout", "weight_norm", "jit", "torch.jit"):
        warnings.filterwarnings("ignore", message=f".*{text}.*")
    for name in ("huggingface_hub", "huggingface_hub.utils._http", "huggingface_hub.file_download", "transformers"):
        logging.getLogger(name).setLevel(logging.ERROR)


class KokoroVoice:
    def __init__(self, voice=None, speed=None, device=None, pipeline=None):
        self.voice = voice or config.KOKORO_VOICE
        self.speed = config.KOKORO_SPEED if speed is None else speed
        if pipeline is None:  # tests pass a fake pipeline, so torch and the model are not needed
            quiet_startup_warnings()
            from kokoro import KPipeline  # imported here: Piper-only setups never need torch
            # 'b' = British English, to match the bm_ voices. repo_id is given only to silence a warning.
            pipeline = KPipeline(lang_code="b", repo_id="hexgrad/Kokoro-82M", device=device or config.KOKORO_DEVICE)
            # Loading the voice file now makes a wrong KOKORO_VOICE fail at startup (and fall back to Piper)
            pipeline.load_voice(self.voice)
        self.pipeline = pipeline

    def synthesize(self, text):
        for _graphemes, _phonemes, audio in self.pipeline(text, voice=self.voice, speed=self.speed):
            if audio is None:
                continue
            if hasattr(audio, "detach"):  # a torch tensor
                audio = audio.detach().cpu().numpy()
            samples = np.clip(np.asarray(audio, dtype=np.float32), -1.0, 1.0)
            yield SimpleNamespace(audio_int16_array=(samples * 32767).astype(np.int16), sample_rate=KOKORO_RATE)


def load_piper():
    try:
        from piper_tts import PiperVoice  # newer package name
    except ImportError:
        from piper import PiperVoice
    model = config.VOICES_DIR / f"{config.PIPER_VOICE}.onnx"
    if not model.exists():
        raise FileNotFoundError(
            f"Voice not found: {model}\n"
            f"Download it with: python -m piper.download_voices {config.PIPER_VOICE} --download-dir voices"
        )
    return PiperVoice.load(model)


def build_voice(engine=None, log=print, kokoro_factory=KokoroVoice, piper_factory=load_piper):
    """Returns (voice, engine_name). Kokoro first unless TTS_ENGINE=piper; any Kokoro problem falls back to Piper."""
    engine = (engine or config.TTS_ENGINE).lower()
    if engine not in ("kokoro", "piper"):
        log(f"WARNING: TTS_ENGINE={engine!r} is not 'piper' or 'kokoro', using piper.")
        engine = "piper"
    if engine == "kokoro":
        try:
            return kokoro_factory(), "kokoro"
        except Exception as err:  # missing package, no model download, bad voice name, espeak-ng problem...
            log(f"WARNING: Kokoro voice unavailable ({type(err).__name__}: {err}).\n"
                "         Using the Piper voice instead. To fix: run .\\run.ps1 -Mode doctor and follow the Kokoro lines.")
    return piper_factory(), "piper"


if __name__ == "__main__":  # setup.ps1 runs this to download the Kokoro model (~330MB) ahead of time
    try:
        voice = KokoroVoice()
        seconds = sum(len(c.audio_int16_array) for c in voice.synthesize("Kokoro is ready.")) / KOKORO_RATE
    except Exception as err:
        print(f"Kokoro could not be set up: {type(err).__name__}: {err}")
        sys.exit(1)
    print(f"Kokoro ready: voice {config.KOKORO_VOICE}, {seconds:.1f}s test sentence")
