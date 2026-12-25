"""Which is the smallest Whisper that hears as well as small.en? Made-up people (Piper voices) say Jarvis requests, clean
and over noise, and each model writes them down the way Jarvis uses it on the processor. Run by the Install size workflow;
on a PC:  python tests/whisper_sizes.py  (downloads three Whisper models and three voices)"""
import re
import sys
import tempfile
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from jarvis import config  # noqa: E402
from jarvis.humantest.audio import People  # noqa: E402

MODELS = ("tiny.en", "base.en", "small.en")
SAID = ["open notepad", "open the calculator", "open youtube", "what time is it", "set a timer for ten minutes",
        "cancel the pasta timer", "take a note under physics force equals mass times acceleration", "search my notes for photosynthesis",
        "remember that my favourite colour is green", "what is the capital of Lesotho", "close this tab", "scroll down",
        "turn the volume down", "what is on my screen", "search the web for load shedding today", "pause the music",
        "how long is left on my timers", "stop", "yes", "no thank you", "open file explorer", "play some jazz on youtube",
        "what did I ask you yesterday", "tell me about the moon", "how hot is my graphics card"]
CONDITIONS = {"quiet room": None, "noise 10 dB": 10.0, "noise 5 dB": 5.0}


def words(text):
    text = text.lower().replace("10", "ten").replace("you tube", "youtube")
    return re.sub(r"[^a-z' ]", " ", text).split()


def errors(said, heard):
    row = list(range(len(heard) + 1))
    for i, a in enumerate(said, 1):
        last, row[0] = row[0], i
        for j, b in enumerate(heard, 1):
            last, row[j] = row[j], min(row[j] + 1, row[j - 1] + 1, last + (a != b))
    return row[-1]


def main():
    from faster_whisper import WhisperModel

    people = People(Path(tempfile.gettempdir()) / "whisper-size-voices")
    rng = np.random.default_rng(1)
    clips = {name: [] for name in CONDITIONS}
    for i, text in enumerate(SAID):
        for voice in people.names[:3]:
            clean = np.concatenate([np.zeros(4000), people.say(text, voice), np.zeros(4000)]).astype(np.float32)
            noise = rng.standard_normal(len(clean)).astype(np.float32)
            noise = np.convolve(noise, np.ones(8) / 8, "same").astype(np.float32)  # duller than hiss, more like a fan
            speech = np.sqrt(np.mean(clean[np.abs(clean) > 0.01] ** 2))
            for name, snr in CONDITIONS.items():
                mixed = clean if snr is None else clean + noise * (speech / 10 ** (snr / 20) / np.sqrt(np.mean(noise ** 2)))
                clips[name].append((text, np.clip(mixed, -1, 1).astype(np.float32)))
    print(f"| Model | {' | '.join(f'{c}: word errors, whole request right' for c in CONDITIONS)} |")
    print("|---|" + "---|" * len(CONDITIONS))
    for model_name in MODELS:
        model = WhisperModel(model_name, device="cpu", compute_type="int8")
        cells = []
        for name in CONDITIONS:
            wrong = total = right = 0
            for text, audio in clips[name]:
                segments, _ = model.transcribe(audio, language="en", beam_size=config.WHISPER_CPU_BEAM, vad_filter=True,
                                               hotwords=config.WHISPER_HOTWORDS, condition_on_previous_text=False, without_timestamps=True)
                heard = words(" ".join(s.text for s in segments))
                e = errors(words(text), heard)
                wrong, total, right = wrong + e, total + len(words(text)), right + (e == 0)
            cells.append(f"{100 * wrong / total:.1f}%, {right}/{len(clips[name])}")
        print(f"| {model_name} | {' | '.join(cells)} |", flush=True)


if __name__ == "__main__":
    main()
