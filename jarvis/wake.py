"""Always-listening mode: wait for "hey jarvis", then record until you stop talking."""
import time
from collections import deque

import numpy as np
import sounddevice as sd

from . import bargein, config, followup, games, identity, wakelog, wakemodel
from .gain import AutoGain

SAMPLE_RATE = 16000
WAKE_BLOCK = 1280  # openWakeWord wants 80 ms chunks (1280 samples at 16 kHz)
VAD_BLOCK = 512  # silero-vad judges 32 ms windows at 16 kHz
SPEECH_PROB = 0.5
SILENCE_END = config.ENDPOINT_SILENCE  # seconds of quiet that mean "finished talking" (.env: ENDPOINT_SILENCE)
NO_SPEECH_TIMEOUT = 5.0  # give up if you say nothing after the wake word
MAX_SECONDS = 15.0
PRE_ROLL_FRAMES = 3  # ~100 ms kept from before the first voiced frame of a phrase
WORDS_PAUSE_FRAMES = 12  # ~0.4 s of quiet ends a phrase: then Whisper checks it for "jarvis"
WORDS_MIN_FRAMES = 6  # ~0.2 s of voice: shorter is a click or a cough, not "hey jarvis"
WORDS_MAX_FRAMES = 190  # ~6 s: longer is talk (TV, a call), checked once and dropped
NEAR_KEEP_FRAMES = 62  # ~2 s of sound kept, to read again after a near miss in a game
NEAR_WAIT_FRAMES = 47  # ~1.5 s: a pause comes first in a quiet room, and then the ordinary check has done it
NEAR_EVERY = 3.0  # seconds between two such checks: Whisper takes the game's CPU for over a second


class WakeListener:
    mic = None  # the SharedMic (main.py sets it); None = open a stream each time
    transcribe = None  # Whisper, for waking on the word "jarvis" (main.py sets it)
    woke_by, wake_prefix, wake_text = None, (), ""
    clock = staticmethod(time.monotonic)
    _near_at = float("-inf")  # when a "hey <name close to Jarvis>" was last heard
    _looked_at = float("-inf")  # when a near miss last had its second look
    ignored = 0  # phrases without the name: counted, never written
    key = "hey_jarvis"  # the model's name in openWakeWord's answers
    def __init__(self):
        import openwakeword
        from openwakeword.model import Model
        from silero_vad_lite import SileroVAD

        openwakeword.utils.download_models(model_names=["hey_jarvis"])  # skips files already on disk
        # onnx because the tflite runtime is not available on Windows
        self.wake, self.key = None, "hey_jarvis"
        if (own := wakemodel.personal()) is not None:  # trained on your voice (run.ps1 -Mode wakeword)
            try:
                self.wake, self.key = Model(wakeword_models=[str(own)], inference_framework="onnx"), own.stem
            except Exception as err:  # a broken file must not leave him deaf
                print(f"(Your wake model {own.name} did not load, using the standard one: {type(err).__name__})")
        if self.wake is None:
            self.wake = Model(wakeword_models=["hey_jarvis"], inference_framework="onnx")
        self.vad = SileroVAD(SAMPLE_RATE)
        self.gain = AutoGain() if config.WAKE_GAIN is None else None  # None in config = automatic
        self.fixed_gain = config.WAKE_GAIN
        self.last_score = 0.0  # highest wake score of the last wait: the selftest logs it
        self.log = print

    def model_score(self, chunk):
        """The wake model's score. The standard "hey jarvis" one is always 0 under another name: it must not wake it then."""
        if identity.is_custom() and self.key == "hey_jarvis":
            return 0.0
        return float(self.wake.predict(chunk)[self.key])

    def rearm(self):
        """Back to a clean "waiting for hey jarvis" state: forget old audio in the wake model and the voice detector.
        Called on EVERY way into idle (after a reply, a closed follow-up window, a heard-nothing)."""
        self.wake.reset()  # forget old audio so the last reply can't trigger it again
        self.vad.reset()  # NOT the boost: your mic is as quiet as it was a second ago

    def _boost(self, block, speech=None):
        if self.gain:
            return self.gain.apply(block, learn=speech)
        if self.fixed_gain and self.fixed_gain != 1.0:
            return np.clip(block.astype(np.float32) * self.fixed_gain, -32768, 32767).astype(np.int16)
        return block

    def _listen(self, dtype):
        """The shared mic when there is one (normal use), else a fresh sounddevice stream (old behaviour, some tests)."""
        if self.mic is not None:
            return self.mic.listen(dtype)
        return sd.InputStream(samplerate=SAMPLE_RATE, channels=1, dtype=dtype, blocksize=VAD_BLOCK)

    def wait_for_wake_word(self, timeout=None, on_listening=None):
        """Block until you wake him (True), or until `timeout` seconds pass (False). Two ways to wake him, first one wins:
          1. the openWakeWord model scores "hey jarvis" above WAKE_THRESHOLD, or
          2. (WAKE_WORDS on) the voice detector hears a short phrase and Whisper writes "jarvis" in it.
        Afterwards: woke_by is "model" or "words"; wake_prefix holds audio to treat as the start of your request
        (only when Whisper heard more than the wake word, e.g. "hey jarvis what time is it" said in one breath).
        `on_listening` (optional) is called once the mic is really listening, e.g. to beep "talk now"."""
        self.rearm()
        self.last_score, self.woke_by, self.wake_prefix, self.wake_text = 0.0, None, [], ""
        end = None if timeout is None else time.monotonic() + timeout
        shown = 0.0
        streak = 0  # how many 80 ms blocks in a row scored above the threshold
        phrase_score = 0.0  # best score during the phrase Whisper is about to read
        pending = np.zeros(0, dtype=np.int16)
        phrase, voiced, quiet = [], 0, 0
        before = deque(maxlen=PRE_ROLL_FRAMES)  # the start of a word is soft: keep a little audio from before it
        use_words = (config.WAKE_WORDS or identity.is_custom()) and self.transcribe is not None
        recent = deque(maxlen=NEAR_KEEP_FRAMES)
        near, near_left = 0.0, 0  # the best near-miss score still waiting for its second look, and how long it waits
        with self._listen("float32") as stream:
            if on_listening:
                on_listening()
            while end is None or time.monotonic() < end:
                block, _ = stream.read(VAD_BLOCK)
                frame = np.asarray(block, dtype=np.float32).reshape(-1)
                speech = self.vad.process(frame) >= SPEECH_PROB
                recent.append(frame)
                pending = np.concatenate([pending, np.clip(frame * 32768.0, -32768, 32767).astype(np.int16)])
                while len(pending) >= WAKE_BLOCK:  # openWakeWord wants 80 ms blocks, the voice detector 32 ms
                    chunk, pending = pending[:WAKE_BLOCK], pending[WAKE_BLOCK:]
                    score = self.model_score(self._boost(chunk, speech))
                    self.last_score = max(self.last_score, score)
                    if config.WAKE_DEBUG and score >= 0.2 and score > shown + 0.05:
                        shown = score  # near misses explain "I said it and nothing happened"
                        self.log(f"[wake] score={score:.2f} (needs {config.WAKE_THRESHOLD}) wake-word boost={self._gain_now():.1f}x")
                    streak = streak + 1 if score >= config.WAKE_THRESHOLD else 0
                    phrase_score = max(phrase_score, score)
                    # WHY only in a game: its noise never lets the phrase end, so Whisper is never asked (WAKE_NEAR 0 = off)
                    if use_words and 0 < config.WAKE_NEAR <= score < config.WAKE_THRESHOLD and (near or games.running()):
                        near_left = near_left if near else NEAR_WAIT_FRAMES
                        near = max(near, score)
                    # two medium blocks or one strong one: a lone medium spike (a click, a TV word) is not enough
                    if (streak >= config.WAKE_FRAMES or score >= config.WAKE_STRONG) and not identity.test_running_elsewhere():
                        self.woke_by = "model"
                        wakelog.log_trigger("model", self.last_score, config.WAKE_THRESHOLD, streak, self._gain_now())
                        self._debug_result()
                        return True
                if not use_words:
                    continue
                # ---- way 2: a short phrase with "jarvis" in it, checked by Whisper when you pause ----
                if speech:
                    if not phrase:
                        phrase = list(before)
                    phrase.append(frame)
                    voiced, quiet = voiced + 1, 0
                elif phrase:
                    phrase.append(frame)
                    quiet += 1
                else:
                    before.append(frame)
                    phrase_score = 0.0
                if phrase and (quiet >= WORDS_PAUSE_FRAMES or len(phrase) >= WORDS_MAX_FRAMES):
                    if voiced >= WORDS_MIN_FRAMES and not identity.test_running_elsewhere() and self._phrase_has_wake(phrase, phrase_score):
                        self.woke_by = "words"
                        wakelog.log_trigger("words", self.last_score, config.WAKE_THRESHOLD, 0, self._gain_now(), self.wake_text)
                        self._debug_result()
                        return True
                    if voiced >= WORDS_MIN_FRAMES:
                        near = 0.0  # Whisper has just read it
                    phrase, voiced, quiet, phrase_score = [], 0, 0, 0.0
                    before.clear()
                if near:
                    near_left -= 1
                    if near_left <= 0:
                        score, near = near, 0.0
                        if self._second_look(list(recent), score):
                            self.woke_by = "words"
                            wakelog.log_trigger("words", self.last_score, config.WAKE_THRESHOLD, 0, self._gain_now(), self.wake_text)
                            self._debug_result()
                            return True
        self._debug_result()
        return False

    def _second_look(self, frames, score):
        """A near miss in a game: ask Whisper about the last two seconds. The time it took is printed, to judge its cost."""
        now = self.clock()
        if now - self._looked_at < NEAR_EVERY or identity.test_running_elsewhere():
            return False
        self._looked_at = now
        found = self._phrase_has_wake(frames, score)
        self.log(f"[wake] near miss {score:.2f} in a game: Whisper took {self.clock() - now:.1f} s, "
                 f"{'heard the name' if found else 'no name'}")
        return found

    def _phrase_has_wake(self, phrase, score=0.0):
        audio = np.concatenate(phrase)
        text = self.transcribe(audio) or ""
        # WHY .last: Whisper's "not sure" filter returns "" for a mumbled "hey James", but still keeps the words
        raw = text or getattr(getattr(getattr(self.transcribe, "__self__", None), "last", None), "text", "")
        found = followup.mentions_wake(raw)
        if not found and followup.near_name(raw) and score >= config.WAKE_THRESHOLD:
            found = True  # the wake model half heard it too
        elif not found and followup.near_name(raw):
            now = self.clock()
            found = now - self._near_at <= followup.NEAR_SECONDS  # the second try within 15 s: you are calling him
            self._near_at = float("-inf") if found else now
        text = raw
        if config.WAKE_DEBUG:
            if found:
                if self.ignored:
                    self.log(f"[wake] ignored {self.ignored} phrases without the name")
                    self.ignored = 0
                self.log(f"[wake] words: Whisper heard {followup.from_name(text) or text!r} -> WAKE")
        if not found:
            self.ignored += 1  # speech before the wake word is only counted
        if found:
            self.wake_text = followup.from_name(text) or text
            rest, _ = followup.strip_wake(text)
            if rest:  # you said the request in the same breath: it is the start of the recording
                self.wake_prefix = phrase
        return found

    def _gain_now(self):
        return getattr(self.gain, "gain", None) or self.fixed_gain or 1.0

    def _debug_result(self):
        if config.WAKE_DEBUG:
            self.log(f"[wake] result: woke_by={self.woke_by} best_score={self.last_score:.2f} wake-word boost={self._gain_now():.1f}x")

    def record_request(self, prefix=(), backchannel=None, no_speech_timeout=None, start_detector=None,
                       boost=False) -> np.ndarray:
        """Record until you pause. Returns float32 audio, or an empty array if you said nothing.
        `prefix` = audio already captured (the words that interrupted Jarvis), kept at the start.
        `no_speech_timeout`: seconds to wait for you to start talking (default NO_SPEECH_TIMEOUT; the follow-up window passes its own).
        `start_detector` (follow-up window): the barge-in detector decides when you started talking, instead of one
        voiced frame. Same rule that makes "stop" reliable: sure voice + loud enough + several frames.
        `boost` (yes/no answers): lift a quiet mic before the voice detector and Whisper judge it.
        `backchannel` (optional) may say "mm-hm" at a pause; only the main request passes it, never a yes/no answer."""
        self.vad.reset()  # every recording starts with a clean voice detector
        if start_detector is not None:
            start_detector.reset()
        chunks, heard_speech, quiet = list(prefix), bool(len(prefix)), 0.0
        elapsed = len(chunks) * VAD_BLOCK / SAMPLE_RATE
        speech_seconds, mute_until = 0.0, 0.0  # mute_until: our own "mm-hm" is playing, don't judge those frames
        step = VAD_BLOCK / SAMPLE_RATE
        give_up = NO_SPEECH_TIMEOUT if no_speech_timeout is None else no_speech_timeout
        # WHY: at this mic's level (about 0.005) a quiet "yes" scores 0.3 on the voice detector and counts as silence
        lift = AutoGain(block_seconds=step) if boost else None
        if lift is not None and getattr(self, "gain", None) is not None:
            lift.level = self.gain.level  # start from what the wake listener already knows about your voice
        with self._listen("float32") as stream:
            while elapsed < MAX_SECONDS:
                block, _ = stream.read(VAD_BLOCK)
                block = np.asarray(block, dtype=np.float32).reshape(-1)
                if lift is not None:
                    block = lift.apply(np.clip(block * 32768.0, -32768, 32767).astype(np.int16)).astype(np.float32) / 32768.0
                chunks.append(block)
                elapsed += step
                if elapsed < mute_until:
                    continue
                prob = self.vad.process(block)
                if not heard_speech and start_detector is not None:
                    if start_detector.feed(bargein.rms(block), float(prob), 0.0):  # 0.0: he is silent now, no echo
                        heard_speech, quiet = True, 0.0
                        keep = start_detector.frames_since_onset + bargein.PRE_ROLL_FRAMES
                        chunks = chunks[-keep:]  # only your words, not the quiet (or the beep) before them
                        speech_seconds += step * start_detector.frames_since_onset
                    elif elapsed >= give_up:
                        return np.zeros(0, dtype=np.float32)
                    continue
                if prob >= SPEECH_PROB:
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

    def record_followup(self, seconds):
        """The follow-up window: up to `seconds` for you to start talking, judged by the barge-in detector."""
        return self.record_request((), None, no_speech_timeout=seconds, start_detector=bargein.BargeInDetector())
