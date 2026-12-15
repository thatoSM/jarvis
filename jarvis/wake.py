"""Always-listening mode: wait for "hey jarvis", then record until you stop talking."""
import time

import numpy as np
import sounddevice as sd

from . import config
from .gain import AutoGain

SAMPLE_RATE = 16000
WAKE_BLOCK = 1280  # openWakeWord wants 80 ms chunks (1280 samples at 16 kHz)
VAD_BLOCK = 512  # silero-vad judges 32 ms windows at 16 kHz
SPEECH_PROB = 0.5
SILENCE_END = 0.8  # seconds of quiet that mean "finished talking"
NO_SPEECH_TIMEOUT = 5.0  # give up if you say nothing after the wake word
MAX_SECONDS = 15.0


class WakeListener:
    def __init__(self):
        import openwakeword
        from openwakeword.model import Model
        from silero_vad_lite import SileroVAD

        openwakeword.utils.download_models(model_names=["hey_jarvis"])  # skips files already on disk
        # onnx because the tflite runtime is not available on Windows
        self.wake = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
        self.vad = SileroVAD(SAMPLE_RATE)
        self.gain = AutoGain() if config.WAKE_GAIN is None else None  # None in config = automatic
        self.fixed_gain = config.WAKE_GAIN
        self.last_score = 0.0  # highest wake score of the last wait: the selftest logs it
        self.log = print

    def rearm(self):
        """Back to a clean "waiting for hey jarvis" state: forget old audio in the wake model and the voice detector.
        Called on EVERY way into idle (after a reply, a closed follow-up window, a heard-nothing)."""
        self.wake.reset()  # forget old audio so the last reply can't trigger it again
        self.vad.reset()
        if self.gain:
            self.gain.reset()

    def _boost(self, block):
        if self.gain:
            return self.gain.apply(block)
        if self.fixed_gain and self.fixed_gain != 1.0:
            return np.clip(block.astype(np.float32) * self.fixed_gain, -32768, 32767).astype(np.int16)
        return block

    def wait_for_wake_word(self, timeout=None, on_listening=None):
        """Block until someone says "hey jarvis" (True), or until `timeout` seconds pass (False). Only listens while this runs.
        `on_listening` (optional) is called once the mic is really open, e.g. to beep "talk now"."""
        self.rearm()
        self.last_score = 0.0
        end = None if timeout is None else time.monotonic() + timeout
        shown = 0.0
        # The mic is closed whenever Jarvis speaks, so he can't hear himself.
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=WAKE_BLOCK) as stream:
            if on_listening:
                on_listening()
            while end is None or time.monotonic() < end:
                block, _ = stream.read(WAKE_BLOCK)
                scores = self.wake.predict(self._boost(block.flatten()))
                score = float(scores["hey_jarvis"])
                self.last_score = max(self.last_score, score)
                if config.WAKE_DEBUG and score >= 0.2 and score > shown + 0.05:
                    shown = score  # near misses explain "I said it and nothing happened"
                    self.log(f"[wake] score={score:.2f} (needs {config.WAKE_THRESHOLD}) gain={getattr(self.gain, 'gain', self.fixed_gain):.1f}")
                if score >= config.WAKE_THRESHOLD:
                    return True
        return False

    def record_request(self, prefix=(), backchannel=None, no_speech_timeout=None) -> np.ndarray:
        """Record until you pause. Returns float32 audio, or an empty array if you said nothing.
        `prefix` = audio already captured (the words that interrupted Jarvis), kept at the start.
        `no_speech_timeout`: seconds to wait for you to start talking (default NO_SPEECH_TIMEOUT; the follow-up window passes its own).
        `backchannel` (optional) may say "mm-hm" at a pause; only the main request passes it, never a yes/no answer."""
        self.vad.reset()  # every recording starts with a clean voice detector
        chunks, heard_speech, quiet = list(prefix), bool(len(prefix)), 0.0
        elapsed = len(chunks) * VAD_BLOCK / SAMPLE_RATE
        speech_seconds, mute_until = 0.0, 0.0  # mute_until: our own "mm-hm" is playing, don't judge those frames
        step = VAD_BLOCK / SAMPLE_RATE
        give_up = NO_SPEECH_TIMEOUT if no_speech_timeout is None else no_speech_timeout
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="float32", blocksize=VAD_BLOCK) as stream:
            while elapsed < MAX_SECONDS:
                block, _ = stream.read(VAD_BLOCK)
                block = block.flatten()
                chunks.append(block)
                elapsed += step
                if elapsed < mute_until:
                    continue
                if self.vad.process(block) >= SPEECH_PROB:
                    heard_speech, quiet = True, 0.0
                    speech_seconds += step
                else:
                    quiet += step
                    if heard_speech and quiet < SILENCE_END and backchannel and backchannel.should_fire(elapsed, speech_seconds, quiet):
                        mute_until = elapsed + backchannel.fire(elapsed)
                        quiet = 0.0  # his sound is not a pause in your speech
                if heard_speech and quiet >= SILENCE_END:
                    break
                if not heard_speech and elapsed >= give_up:
                    return np.zeros(0, dtype=np.float32)
        return np.concatenate(chunks)
