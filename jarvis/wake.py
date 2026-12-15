"""Always-listening mode: wait for "hey jarvis", then record until you stop talking."""
import numpy as np
import sounddevice as sd

SAMPLE_RATE = 16000
WAKE_BLOCK = 1280  # openWakeWord wants 80 ms chunks (1280 samples at 16 kHz)
WAKE_THRESHOLD = 0.5  # raise to 0.6-0.7 if it triggers by accident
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

    def wait_for_wake_word(self):
        """Block until someone says "hey jarvis". Only listens while this runs."""
        self.wake.reset()  # forget old audio so the last reply can't trigger it again
        # The mic is closed whenever Jarvis speaks, so he can't hear himself.
        with sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype="int16", blocksize=WAKE_BLOCK) as stream:
            while True:
                block, _ = stream.read(WAKE_BLOCK)
                scores = self.wake.predict(block.flatten())
                if scores["hey_jarvis"] >= WAKE_THRESHOLD:
                    return

    def record_request(self, prefix=(), backchannel=None, no_speech_timeout=None) -> np.ndarray:
        """Record until you pause. Returns float32 audio, or an empty array if you said nothing.
        `prefix` = audio already captured (the words that interrupted Jarvis), kept at the start.
        `no_speech_timeout`: seconds to wait for you to start talking (default NO_SPEECH_TIMEOUT; the follow-up window passes its own).
        `backchannel` (optional) may say "mm-hm" at a pause; only the main request passes it, never a yes/no answer."""
        self.vad.reset()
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
