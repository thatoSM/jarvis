"""Does the wake-word boost help or hurt what is sent to Google? The same spoken clips, as the microphone gives them and after
the boost, through the same speech recogniser. Whisper stands in for Google here: CI has no key.

    python tests/boost_compare.py VOICE.onnx [VOICE.onnx ...]"""
import difflib
import re
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from jarvis.gain import AutoGain  # noqa: E402
from jarvis.hearme import SENTENCES  # noqa: E402

RATE, BLOCK = 16000, 2048
NOISE = 0.0008  # the hiss of a quiet room, on a 0-1 scale
LEVELS = {"quiet mic (yours, 0.007)": 0.007, "very quiet mic (0.003)": 0.003, "normal mic (0.05)": 0.05}


def words(text):
    return re.sub(r"[^a-z0-9' ]", " ", text.lower().replace("6", "six").replace("7", "seven").replace("10", "ten").replace("5", "five")).split()


def errors(want, got):
    ops = difflib.SequenceMatcher(None, want, got, autojunk=False).get_opcodes()
    return sum(max(b - a, d - c) for kind, a, b, c, d in ops if kind != "equal")


def speak(voice, text):
    pcm = np.concatenate([chunk.audio_int16_array for chunk in voice.synthesize(text)]).astype(np.float32) / 32768.0
    at = np.arange(0, len(pcm), voice.config.sample_rate / RATE)
    return np.interp(at, np.arange(len(pcm)), pcm)


def at_the_mic(clean, level, rng):
    """The clip at your microphone's loudness, with a little of the room before and after it."""
    loud = np.abs(clean) > 0.05 * np.abs(clean).max()
    clean = clean * level / np.sqrt(np.mean(clean[loud] ** 2))
    clip = np.concatenate([np.zeros(RATE), clean, np.zeros(RATE)])
    clip = clip + rng.normal(0, NOISE, len(clip))
    return (np.clip(clip, -1, 1) * 32767).astype(np.int16)


def boosted(pcm):
    gain = AutoGain(block_seconds=BLOCK / RATE)
    return np.concatenate([gain.apply(pcm[at:at + BLOCK]) for at in range(0, len(pcm), BLOCK)])


def main():
    from faster_whisper import WhisperModel
    from piper import PiperVoice
    whisper = WhisperModel("small.en", device="cpu", compute_type="int8")
    rng, totals, count = np.random.default_rng(7), {}, 0
    for path in sys.argv[1:]:
        voice = PiperVoice.load(path)
        for text in SENTENCES:
            clean, want = speak(voice, text), words(text)
            count += len(want)
            for name, level in LEVELS.items():
                raw = at_the_mic(clean, level, rng)
                for how, pcm in (("as the mic gave it", raw), ("with the boost", boosted(raw))):
                    segments, _ = whisper.transcribe(pcm.astype(np.float32) / 32768.0, beam_size=5, language="en")
                    row = totals.setdefault((name, how), [0, 0])
                    row[0] += errors(want, words(" ".join(s.text for s in segments)))
                    row[1] += int(np.sum(np.abs(pcm.astype(np.int32)) >= 32767))
    print(f"{len(sys.argv) - 1} voices, {len(SENTENCES)} sentences each, {count} words\n\n| Microphone | Sound | Word errors | Clipped samples |\n|---|---|---|---|")
    for (name, how), (wrong, clipped) in totals.items():
        print(f"| {name} | {how} | {100 * wrong / count:.1f}% | {clipped} |")


if __name__ == "__main__":
    main()
