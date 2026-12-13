"""Piper text-to-speech that speaks a reply sentence by sentence."""
import queue
import re
import threading
import time

import numpy as np
import sounddevice as sd

from .config import PIPER_VOICE, VOICES_DIR

try:
    from piper_tts import PiperVoice  # newer package name
except ImportError:
    from piper import PiperVoice

SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def split_sentences(text):
    text = re.sub(r"[*_`#]", "", text)  # markdown symbols would be read aloud
    return [s.strip() for s in SENTENCE_END.split(text) if s.strip()]


class Speaker:
    def __init__(self):
        model = VOICES_DIR / f"{PIPER_VOICE}.onnx"
        if not model.exists():
            raise FileNotFoundError(
                f"Voice not found: {model}\n"
                f"Download it with: python -m piper.download_voices {PIPER_VOICE} --download-dir voices"
            )
        self.voice = PiperVoice.load(model)
        # Two stages joined by queues: while sentence 1 plays, sentence 2 is synthesized.
        self._spoke_at = None  # when speak() was called, for the latency log
        self._streaming = False
        self._first_audio_at = None
        self._text_q = queue.Queue()
        self._audio_q = queue.Queue(maxsize=2)  # small buffer so we never synthesize far ahead
        threading.Thread(target=self._synth_worker, daemon=True).start()
        threading.Thread(target=self._play_worker, daemon=True).start()

    def speak(self, text):
        """Returns immediately; audio plays in the background."""
        self._spoke_at, self._first_audio_at = time.perf_counter(), None
        for sentence in split_sentences(text):
            self._text_q.put(sentence)

    def speak_part(self, text):
        """Queue one piece of a reply that is still being written; timing starts at the first piece."""
        if not self._streaming:
            self._spoke_at, self._first_audio_at, self._streaming = time.perf_counter(), None, True
        for sentence in split_sentences(text):
            self._text_q.put(sentence)

    def wait(self):
        """Block until everything queued has finished playing."""
        self._text_q.join()
        self._audio_q.join()
        self._streaming = False

    def first_speech_seconds(self):
        """Seconds from speak() until the first sound started, or None."""
        if self._spoke_at is None or self._first_audio_at is None:
            return None
        return self._first_audio_at - self._spoke_at

    def stop(self):
        """Drop anything not yet played (the current sentence still finishes)."""
        for q in (self._text_q, self._audio_q):
            while True:
                try:
                    q.get_nowait()
                    q.task_done()
                except queue.Empty:
                    break

    def _synth_worker(self):
        while True:
            sentence = self._text_q.get()
            try:
                chunks = list(self.voice.synthesize(sentence))
                if chunks:
                    audio = np.concatenate([c.audio_int16_array for c in chunks])
                    self._audio_q.put((audio, chunks[0].sample_rate))
            except Exception as err:  # one bad sentence shouldn't kill the voice
                print(f"(TTS error: {err})")
            finally:
                self._text_q.task_done()

    def _play_worker(self):
        while True:
            audio, rate = self._audio_q.get()
            try:
                if self._first_audio_at is None:
                    self._first_audio_at = time.perf_counter()
                sd.play(audio, rate)
                sd.wait()
            except Exception as err:
                print(f"(Audio playback error: {err})")
            finally:
                self._audio_q.task_done()
