"""How well does a name wake him? Missed wakes, false wakes and delay, on made-up (Piper) voices.

The real WakeListener, silero-vad, openWakeWord and Whisper are fed audio from memory instead of a microphone. It is not a
test of YOUR voice or room, and CI hears with small.en on a CPU (your GPU model is bigger and faster). Compare the rows with
each other, not with real life. Run:  python tests/wake_bench.py   (needs the real requirements, downloads Piper voices)"""
import os
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
os.environ["JARVIS_UNDER_TEST"] = "1"  # its own empty data folder
os.environ.setdefault("WHISPER_DEVICE", "cpu")
os.environ.setdefault("WHISPER_MODEL", "small.en")

import numpy as np  # noqa: E402

from jarvis import config, identity  # noqa: E402
from jarvis.stt import Transcriber  # noqa: E402
from jarvis.wake import SAMPLE_RATE, VAD_BLOCK, WakeListener  # noqa: E402

NAMES = ["Jarvis", "Athena", "Orion", "Nova"]
VOICES = ["en_GB-alan-medium", "en_GB-alba-medium", "en_GB-northern_english_male-medium", "en_US-amy-medium", "en_US-ryan-medium"]
CALLS = ["Hey {n}.", "{n}.", "Hey {n}, what time is it?"]
# ordinary talk that is NOT for him, with words that sound a bit like the names
OTHERS = ["What time is the match tonight?", "I can't find my charger anywhere.", "Hey James, come and look at this.",
          "Travis said he would be late.", "That is a nice car.", "Turn the music down a bit.", "Hey Tina, are you ready?",
          "The arena was completely full.", "We ate at the Italian place.", "Orange juice or water?", "Hey man, how are you?",
          "There is no bread left.", "I want a new phone over the holidays.", "Her name is Anna.", "It was an iron gate.",
          "Hey Noah, pass me that."]
CONDITIONS = ["clean", "noisy", "quiet"]


class Done(Exception):
    pass


class Mic:
    """Gives the listener one clip, block by block, and remembers how far it got."""

    def __init__(self, audio):
        self.audio, self.at = audio, 0

    def listen(self, dtype):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        return False

    def read(self, frames):
        if self.at >= len(self.audio):
            raise Done()
        block = self.audio[self.at:self.at + frames]
        self.at += frames
        return np.pad(block, (0, frames - len(block))).astype(np.float32).reshape(-1, 1), False


def voices():
    from piper import PiperVoice
    config.VOICES_DIR.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "-m", "piper.download_voices", *VOICES, "--download-dir", str(config.VOICES_DIR)], check=True)
    return [PiperVoice.load(config.VOICES_DIR / f"{v}.onnx") for v in VOICES]


def speak(voice, text):
    chunks = list(voice.synthesize(text))
    audio = np.concatenate([c.audio_int16_array for c in chunks]).astype(np.float32) / 32768.0
    rate = chunks[0].sample_rate
    return np.interp(np.arange(0, len(audio), rate / SAMPLE_RATE), np.arange(len(audio)), audio).astype(np.float32)


def clip(speech, condition, rng):
    """(audio, sample where the speech ends). Levels copy a quiet-ish desk microphone."""
    level = {"clean": 0.05, "noisy": 0.05, "quiet": 0.008}[condition]
    speech = speech * (level / max(1e-6, float(np.sqrt(np.mean(speech ** 2)))))
    lead, tail = np.zeros(SAMPLE_RATE, np.float32), np.zeros(SAMPLE_RATE * 2, np.float32)
    audio = np.concatenate([lead, speech, tail])
    noise = level * 0.3 if condition == "noisy" else 0.0004  # noisy = about 10 dB under the voice
    return np.clip(audio + rng.normal(0, noise, len(audio)), -1, 1).astype(np.float32), len(lead) + len(speech)


def main():
    loaded = voices()
    stt = Transcriber()
    listener = WakeListener()
    spent = [0.0]

    def transcribe(audio):
        start = time.perf_counter()
        try:
            return stt.transcribe(audio)
        finally:
            spent[0] += time.perf_counter() - start

    listener.transcribe = transcribe
    rng = np.random.default_rng(0)
    said = {}

    def run(voice_index, text, condition):
        if (voice_index, text) not in said:
            said[voice_index, text] = speak(loaded[voice_index], text)
        audio, end = clip(said[voice_index, text], condition, rng)
        listener.mic, spent[0] = Mic(audio), 0.0
        try:
            woke = listener.wait_for_wake_word()
        except Done:
            woke = False
        # delay after you stop talking: audio still needed, plus Whisper's time when the word check did it
        delay = max(0.0, (listener.mic.at - end) / SAMPLE_RATE) + (spent[0] if listener.woke_by == "words" else 0.0)
        return woke, listener.woke_by, delay

    rows = ["| Name | How it wakes | Missed (clean) | Missed (noisy) | Missed (quiet) | False wakes | Delay, middle | Delay, worst |",
            "|---|---|---|---|---|---|---|---|"]
    for name in sys.argv[1:] or NAMES:  # CI gives each name its own machine
        with identity.preview(name):
            config.WHISPER_HOTWORDS = f"{name}, YouTube, Chrome, Google"
            missed, tried, delays, ways = {c: 0 for c in CONDITIONS}, {c: 0 for c in CONDITIONS}, [], {}
            for condition in CONDITIONS:
                for v in range(len(loaded)):
                    for call in CALLS:
                        woke, way, delay = run(v, call.format(n=name), condition)
                        tried[condition] += 1
                        if woke:
                            ways[way] = ways.get(way, 0) + 1
                            delays.append(delay)
                        else:
                            missed[condition] += 1
                            print(f"missed: {name} {condition} {VOICES[v]} {call.format(n=name)!r}")
            false, total = 0, 0
            for v in range(len(loaded)):
                for text in OTHERS:
                    woke, way, _ = run(v, text, "clean")
                    total += 1
                    if woke:
                        false += 1
                        print(f"false wake: {name} ({way}) {VOICES[v]} {text!r}")
            how = ", ".join(f"{k} {n}" for k, n in sorted(ways.items())) or "never"
            cells = [f"{missed[c]}/{tried[c]}" for c in CONDITIONS]
            middle = f"{np.median(delays):.2f} s" if delays else "-"
            worst = f"{max(delays):.2f} s" if delays else "-"
            rows.append(f"| {name} | {how} | {' | '.join(cells)} | {false}/{total} | {middle} | {worst} |")
    table = "\n".join(rows)
    print(table)
    if os.getenv("GITHUB_STEP_SUMMARY"):
        with open(os.environ["GITHUB_STEP_SUMMARY"], "a", encoding="utf-8") as f:
            f.write(table + "\n")


if __name__ == "__main__":
    main()
