"""Text-to-speech that speaks a reply sentence by sentence. The voice engine (Kokoro or Piper) lives in voices.py."""
import concurrent.futures
import queue
import re
import threading
import time

import numpy as np
import sounddevice as sd

from . import identity, look, quiet, status, voices

BACKCHANNEL_GAIN = 0.35  # quiet enough not to talk over you or to be picked up as speech
SENTENCE_END = re.compile(r"(?<=[.!?])\s+")


def split_sentences(text):
    text = re.sub(r"[*_`#]", "", text)  # markdown symbols would be read aloud
    return [s.strip() for s in SENTENCE_END.split(text) if s.strip()]


def _reset_audio():
    """After speakers are unplugged or the PC slept, the sound library needs to look at the devices again."""
    try:
        sd._terminate()
        sd._initialize()
    except Exception:
        pass


class Speaker:
    def __init__(self, voice=None, engine=None):
        if voice is None:
            voice, engine = voices.build_voice()
        self.voice = voice  # tests pass a fake voice
        self.engine = engine or "custom"  # "kokoro" or "piper"; goes into the latency log
        self.on_sentence_start = None  # captions set this: called as (sentence, seconds) when a sentence starts playing
        self.cues = None  # main.py sets this: the thinking hum must stop the moment the first word plays
        self.divert = None  # main.py sets this: during a Live conversation his Live voice reads instead (live.announce)
        self._diverted = []
        self.divert_level = self.divert_stop = None  # how loud that reading is now, and how to silence it (main.py)
        # Two stages joined by queues: while sentence 1 plays, sentence 2 is synthesized.
        self._spoke_at = None  # when speak() was called, for the latency log
        self._streaming = False
        self._first_audio_at = None
        self._generation = 0  # bumped by interrupt(): sentences and audio from before it are thrown away
        self._played = []  # sentences that started playing = what the user really heard
        self._play_lock = threading.Lock()  # makes "is this still the current reply?" + "start the sound" one step
        self._playing = None  # (int16 audio, sample rate, perf_counter at start) of the sound now playing
        self._backchannels = {}  # phrase -> (quiet audio, rate)
        self._text_q = queue.Queue()
        self._audio_q = queue.Queue(maxsize=2)  # small buffer so we never synthesize far ahead
        threading.Thread(target=self._synth_worker, daemon=True).start()
        threading.Thread(target=self._play_worker, daemon=True).start()

    def _begin(self):
        self._spoke_at, self._first_audio_at = time.perf_counter(), None
        self._played = []

    def speak(self, text, local=False):
        """Returns immediately; audio plays in the background. local=True: this voice, even during a Live conversation."""
        text = identity.show(text)
        if not local and self.divert is not None and (reading := self.divert(text)) is not None:
            self._diverted.append(reading)
            return
        self._begin()
        status.publish("speaking")
        for sentence in split_sentences(text):
            self._text_q.put((self._generation, sentence))

    def speak_part(self, text):
        """Queue one piece of a reply that is still being written; timing starts at the first piece."""
        text = identity.show(text)
        if not self._streaming:
            self._begin()
            self._streaming = True
        status.publish("speaking")
        for sentence in split_sentences(text):
            self._text_q.put((self._generation, sentence))

    def wait(self):
        """Block until everything queued has finished playing."""
        while self._diverted:
            reading = self._diverted[0]  # it stays listed while it plays: is_speaking() and interrupt() need it
            try:
                reading.result(timeout=40)
            except (Exception, concurrent.futures.CancelledError):
                pass  # cancelled with the conversation: nothing left to wait for
            self._diverted = [r for r in self._diverted if r is not reading]
        self._text_q.join()
        self._audio_q.join()
        self._streaming = False

    def wait_local(self):
        """Only this voice's own queue. wait() would also wait for the line Google is reading, which may be waiting for us."""
        self._text_q.join()
        self._audio_q.join()

    def is_speaking(self):
        self._diverted = [f for f in self._diverted if not f.done()]
        return bool(self._diverted) or self._text_q.unfinished_tasks > 0 or self._audio_q.unfinished_tasks > 0

    def played_text(self):
        """What the user heard of the current reply (a sentence cut off mid-way still counts)."""
        return " ".join(self._played)

    def playback_rms(self):
        """Loudness (0-1) of the sound coming out of the speakers right now, for echo handling."""
        if self._diverted and self.divert_level and self._playing is None:
            return self.divert_level()  # the Live voice is reading: its loudness, so his echo is not taken for you
        playing = self._playing
        if playing is None:
            return 0.0
        audio, rate, started = playing
        now = int((time.perf_counter() - started) * rate)
        # a 100 ms window ending a little ahead of "now": speaker-to-mic delay makes the mic hear slightly old sound
        window = audio[max(0, now - rate // 10):max(1, now + rate // 30)]
        return float(np.sqrt(np.mean((window / 32768.0) ** 2))) if len(window) else 0.0

    def prepare_backchannel(self, text):
        if text not in self._backchannels:
            chunks = list(self.voice.synthesize(text))
            audio = np.concatenate([c.audio_int16_array for c in chunks])
            self._backchannels[text] = ((audio * BACKCHANNEL_GAIN).astype(np.int16), chunks[0].sample_rate)

    def backchannel(self, text):
        """Play a short quiet sound while the user is talking (nothing else is playing then).
        Returns its length in seconds."""
        self.prepare_backchannel(text)
        audio, rate = self._backchannels[text]
        sd.play(quiet.silence(audio), rate)  # returns at once; the user keeps talking
        return len(audio) / rate

    def first_speech_seconds(self):
        """Seconds from speak() until the first sound started, or None."""
        if self._spoke_at is None or self._first_audio_at is None:
            return None
        return self._first_audio_at - self._spoke_at

    def first_audio_time(self):
        """perf_counter() value when the first sound of this reply started, or None."""
        return self._first_audio_at

    def interrupt(self):
        """Stop talking right now: cut the sound that is playing and drop everything queued."""
        if self._diverted:
            for reading in list(self._diverted):
                reading.cancel()
            if self.divert_stop:
                self.divert_stop()
        # WHY the lock: the player thread may have checked the generation a moment ago and be about to call
        # sd.play(). Without it, that old sentence started AFTER sd.stop() and played over the new reply.
        with self._play_lock:
            self._generation += 1
            self.stop()
            try:
                sd.stop()  # makes the player thread's sd.wait() return at once
            except Exception as err:
                print(f"(Audio stop error: {err})")
        if self.cues:
            self.cues.stop_thinking()
        self._playing = None
        self._streaming = False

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
            generation, sentence = self._text_q.get()
            try:
                if generation != self._generation:
                    continue  # queued before an interruption
                chunks = list(self.voice.synthesize(sentence))
                if chunks and generation == self._generation:
                    audio = np.concatenate([c.audio_int16_array for c in chunks])
                    self._audio_q.put((generation, sentence, audio, chunks[0].sample_rate))
            except Exception as err:  # one bad sentence shouldn't kill the voice
                print(f"(TTS error: {err})")
            finally:
                self._text_q.task_done()

    def _play_worker(self):
        while True:
            generation, sentence, audio, rate = self._audio_q.get()
            try:
                with self._play_lock:
                    if generation != self._generation:
                        continue
                    if self.cues:
                        self.cues.stop_thinking()  # first word is about to play: fade the hum out
                    if self._first_audio_at is None:
                        self._first_audio_at = time.perf_counter()
                    self._played.append(sentence)
                    audio = quiet.silence(audio)  # quiet time: shown as usual, not heard
                    self._playing = (audio, rate, time.perf_counter())
                    sd.play(audio, rate)
                    look.now.voice(audio, rate)
                    if self.on_sentence_start:
                        try:
                            self.on_sentence_start(sentence, len(audio) / rate)
                        except Exception:
                            pass  # a subtitle problem must never silence the voice
                sd.wait()  # outside the lock, or interrupt() could never get in
            except Exception as err:
                print(f"(Audio playback error: {err}. Check your speakers or headphones; I am looking for them again.)")
                _reset_audio()
            finally:
                self._playing = None
                self._audio_q.task_done()
