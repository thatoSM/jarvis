"""Recorded speech through the real voice detector and real Whisper: no Gemini, no key.

B: with a headset, your voice over him stops him, a quiet video never does, both together still stop him.
A: "yes" said during the question, right after it and 3 s later is understood the first time.
The speech is made with two Piper voices ("you" and "the video"); 20 of each, at least 19 must pass."""
import random
import sys
import tempfile
import wave
from pathlib import Path

import numpy as np
from silero_vad_lite import SileroVAD

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis import answer, bargein, confirm, echo  # noqa: E402
from jarvis.gain import AutoGain  # noqa: E402

RATE, TRIALS, PASS = 16000, 20, 19
YOU_LEVEL = 0.05  # a headset microphone at your mouth (the PC's log: loud answers about 0.05)
VIDEO_LEVEL = 0.008  # loudspeakers across the room into the same microphone


def voice(name):
    from piper import PiperVoice
    model = PiperVoice.load(f"voices/{name}.onnx")

    def say(text, level, speed=1.0):
        with tempfile.NamedTemporaryFile(suffix=".wav") as f:
            with wave.open(f.name, "wb") as out:
                model.synthesize_wav(text, out)
            with wave.open(f.name, "rb") as got:
                rate = got.getframerate()
                audio = np.frombuffer(got.readframes(got.getnframes()), np.int16).astype(np.float32) / 32768.0
        audio = np.interp(np.arange(0, len(audio), rate / RATE * speed), np.arange(len(audio)), audio).astype(np.float32)
        loud = np.abs(audio) > 0.05 * np.abs(audio).max()
        first, last = np.argmax(loud), len(loud) - np.argmax(loud[::-1])
        audio = audio[first:last]
        return audio * (level / max(1e-6, float(np.sqrt(np.mean(audio ** 2)))))
    return say


def noise(seconds, rng):
    return (rng.standard_normal(int(seconds * RATE)) * 0.0006).astype(np.float32)  # the room


def add(base, sound, at):
    start = int(at * RATE)
    end = min(len(base), start + len(sound))
    base[start:end] += sound[:end - start]
    return base


def over_him(talk, mic):
    """Feed the microphone while he talks. True when he would stop."""
    pcm = np.clip(mic * 32768, -32768, 32767).astype(np.int16)
    for i in range(0, len(pcm) - 2047, 2048):
        talk.feed(pcm[i:i + 2048], True, 4.0)
        if talk.cut_now:
            return True
    return False


def talk_over(you, video, rng):
    results = {"your voice stops him": 0, "video alone leaves him talking": 0, "both together stop him": 0}
    mine = ("Stop, that is enough for now.", "No, I meant the other one.", "Wait, open the calculator instead.",
            "Actually, what time is it?", "Hold on, I have a question.")
    theirs = ("Welcome back to the channel, today we are going to try something new.",
              "The match ended two goals to one after a late penalty.", "Subscribe for more videos every single week.")
    for n in range(TRIALS):
        said = you(rng.choice(mine), YOU_LEVEL * rng.uniform(0.8, 1.2), rng.uniform(0.9, 1.1))
        film = np.concatenate([video(rng.choice(theirs), VIDEO_LEVEL * rng.uniform(0.6, 1.2)) for _ in range(3)])
        for name, mic, stops in (("your voice stops him", add(noise(4, rng.np), said, 0.8), True),
                                 ("video alone leaves him talking", add(noise(len(film) / RATE, rng.np), film, 0.0), False),
                                 ("both together stop him", add(add(noise(4, rng.np), film[:4 * RATE], 0.0), said, 0.8), True)):
            talk = echo.TalkOver(SileroVAD(RATE), canceller=lambda far, near: near)
            talk.headphones = talk.own_only = True
            earlier = add(noise(3, rng.np), you("Hey Jarvis, tell me about the weather today.", YOU_LEVEL), 0.3)  # your request
            pcm = np.clip(earlier * 32768, -32768, 32767).astype(np.int16)
            for i in range(0, len(pcm) - 2047, 2048):
                talk.feed(pcm[i:i + 2048], False, 4.0)
            results[name] += over_him(talk, mic) == stops
    return results


def video_at_a_question(video, rng):
    """A video talks during and after a question, as loud as you: nothing of it may count as yes."""
    from jarvis.stt import Transcriber
    stt = Transcriber()
    theirs = ("Welcome back to the channel, today we are going to try something new.",
              "Yesterday the match ended two goals to one after a late penalty.", "Subscribe for more videos every single week.")
    passed = 0
    for _ in range(TRIALS):
        film = video(rng.choice(theirs), YOU_LEVEL * rng.uniform(0.8, 1.2))
        speaker = Speaker(2.5)
        stream = Stream(add(noise(14, rng.np), film, rng.uniform(0.5, 3.0)), speaker)
        gain = AutoGain(block_seconds=bargein.FRAME_SECONDS)

        def lifted(frame, gain=gain):
            return gain.apply(np.clip(frame * 32768, -32768, 32767).astype(np.int16)).astype(np.float32) / 32768.0
        frames, _over = answer.record(stream, speaker, SileroVAD(RATE), lambda: None, True, 10.0, lifted)
        heard = stt.transcribe_answer(np.concatenate([lifted(f) for f in frames])) if frames else ""
        passed += confirm.meaning("Close notepad? Shall I?", heard) is not True
    return {"a video does not answer the question": passed}


class Speaker:
    """He asks the question for `seconds`; with a headset none of it reaches the microphone."""

    def __init__(self, seconds):
        self.seconds, self.read, self.stopped = seconds, 0.0, False

    def is_speaking(self):
        return not self.stopped and self.read < self.seconds

    def playback_rms(self):
        return 0.0

    def interrupt(self):
        self.stopped = True


class Stream:
    def __init__(self, mic, speaker):
        self.mic, self.speaker, self.at = mic, speaker, 0

    def read(self, n):
        block = self.mic[self.at:self.at + n]
        self.at += n
        self.speaker.read += n / RATE
        return np.pad(block, (0, n - len(block))).reshape(-1, 1), False


def first_yes(you, rng):
    from jarvis.stt import Transcriber
    stt = Transcriber()
    question = 2.5  # seconds he talks
    results = {}
    for name, at in (("yes over the question", 1.0), ("yes right after it", question + 0.05), ("yes 3 s later", question + 3.0)):
        results[name] = 0
        for _ in range(TRIALS):
            word = you(rng.choice(("Yes.", "Yes!", "Yeah.", "Yes please.", "Yes, do it.")), YOU_LEVEL * rng.uniform(0.3, 1.2),
                       rng.uniform(0.9, 1.15))
            speaker = Speaker(question)
            stream = Stream(add(noise(14, rng.np), word, at), speaker)
            gain = AutoGain(block_seconds=bargein.FRAME_SECONDS)

            def lifted(frame, gain=gain):
                return gain.apply(np.clip(frame * 32768, -32768, 32767).astype(np.int16)).astype(np.float32) / 32768.0
            frames, _over = answer.record(stream, speaker, SileroVAD(RATE), lambda: None, True, 10.0, lifted)
            heard = stt.transcribe_answer(np.concatenate([lifted(f) for f in frames])) if frames else ""
            results[name] += confirm.meaning("Close notepad? Shall I?", heard) is True
    return results


def main():
    rng = random.Random(28)
    rng.np = np.random.default_rng(28)
    you, video = voice("en_GB-alan-medium"), voice("en_US-ryan-medium")
    results = {**talk_over(you, video, rng), **first_yes(you, rng), **video_at_a_question(video, rng)}
    for name, passed in results.items():
        print(f"{'PASS' if passed >= PASS else 'FAIL'}  {name}: {passed} of {TRIALS}", flush=True)
    return 0 if all(p >= PASS for p in results.values()) else 1


if __name__ == "__main__":
    sys.exit(main())
