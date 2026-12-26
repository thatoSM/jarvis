"""Do other accents wake him, and are their words heard? 14 speakers with 11 accents from the VCTK voices (Piper copies of real speakers, four of them
South African), through the real wake word, voice detector and Whisper. The result goes to data/accents.json for tests/finish_line.py.

Copies of speakers, not people in your room, and online it is Google that hears your words, not Whisper. Your own voice stays unproven.
Run:  python tests/accents.py   (needs requirements.txt; downloads one voice file)"""
import json
import subprocess
import sys

import wake_bench as bench  # noqa: I001  (sets the test folder and the Whisper model first)
import numpy as np

from jarvis.humantest.audio import wer
from jarvis.stt import Transcriber
from jarvis.wake import WakeListener

VOICE = "en_GB-vctk-medium"
SPEAKERS = {"South African 1": "p314", "South African 2": "p323", "South African 3": "p336", "South African 4": "p347", "Indian": "p248",
            "Irish": "p245", "Northern Irish": "p238", "Scottish": "p237", "Welsh": "p253", "Australian": "p326", "New Zealand": "p335",
            "Canadian": "p303", "American": "p294", "English": "p225"}
CALLS = ["Hey Jarvis.", "Hey Jarvis, what time is it?"]
COMMANDS = ["Open Notepad and write a short story.", "Close the second tab.", "What is the weather tomorrow?"]
HEARD = 0.25  # at most one word in four wrong: the meaning still stands


def main():
    from piper import PiperVoice, SynthesisConfig
    folder = bench.config.VOICES_DIR
    folder.mkdir(exist_ok=True)
    subprocess.run([sys.executable, "-m", "piper.download_voices", VOICE, "--download-dir", str(folder)], check=True)
    voice = PiperVoice.load(folder / f"{VOICE}.onnx")
    stt, listener, rng, rows = Transcriber(), WakeListener(), np.random.default_rng(0), []
    listener.transcribe = stt.transcribe

    def speak(speaker, text):
        config = SynthesisConfig(speaker_id=voice.config.speaker_id_map[speaker])
        chunks = list(voice.synthesize(text, syn_config=config))
        sound, rate = np.concatenate([c.audio_int16_array for c in chunks]).astype(np.float32) / 32768.0, chunks[0].sample_rate
        sound = np.interp(np.arange(0, len(sound), rate / bench.SAMPLE_RATE), np.arange(len(sound)), sound).astype(np.float32)
        return bench.clip(sound, str(rng.choice(["clean", "noisy"])), rng)[0]

    def wakes(sound):
        listener.mic = bench.Mic(sound)
        try:
            return bool(listener.wait_for_wake_word())
        except bench.Done:
            return False

    for accent, speaker in SPEAKERS.items():
        for text in CALLS:
            ok = wakes(speak(speaker, text))
            rows.append({"accent": accent, "said": text, "job": "wake", "ok": ok, "got": "he did not wake"})
        for text in rng.choice(bench.OTHERS, 2, replace=False):
            ok = not wakes(speak(speaker, str(text)))
            rows.append({"accent": accent, "said": str(text), "job": "wake", "ok": ok, "got": "he woke"})
        for text in COMMANDS:
            got = stt.transcribe(speak(speaker, text))
            rows.append({"accent": accent, "said": text, "job": "words", "ok": bool(wer(text, got) <= HEARD), "got": f"heard as {got!r}"})
    for row in rows:
        print("ok  " if row["ok"] else "MISS", row["accent"], repr(row["said"]), "" if row["ok"] else row["got"])
    out = bench.ROOT / "data" / "accents.json"
    out.parent.mkdir(exist_ok=True)
    out.write_text(json.dumps(rows), encoding="utf-8")


if __name__ == "__main__":
    main()
