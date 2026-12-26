r"""Your own wake word: record it here, train it for free on Kaggle (tools\train_wake.py, steps in WAKEWORD.md), put it back.

  .\run.ps1 -Mode wakeword                          record 30 "hey <name>" and 10 minutes of the room with the TV on
  .\run.ps1 -Mode wakeword -Install <the zip>       use the trained model
  .\run.ps1 -Mode wakeword -Soak 120                count wakes while only the TV talks (120 minutes)
  .\run.ps1 -Mode wakeword -Remove                  go back to the standard "hey jarvis" model

The recordings are in data\wake-train (never committed). They leave this PC only if you upload the zip to Kaggle."""
import argparse
import json
import re
import shutil
import sys
import time
import wave
import zipfile
from pathlib import Path

import numpy as np

from . import config, identity

RATE = 16000
BLOCK = 1280  # 80 ms, what openWakeWord eats
TAKES = 30
HOW = ("the normal way", "from across the room", "quietly", "quickly", "as if you were tired", "facing away from the microphone")


def slug(name=None) -> str:
    return "hey_" + re.sub(r"[^a-z0-9]+", "_", (name or identity.name()).lower()).strip("_")


def train_dir() -> Path:
    return config.DATA_DIR / "wake-train"


def model_dir() -> Path:
    return config.DATA_DIR / "wake-model"


def personal():
    """Your trained model for the CURRENT name, or None."""
    path = model_dir() / f"{slug()}.onnx"
    return path if path.exists() else None


def listener_model(path=None):
    """(openWakeWord model, its key): yours when there is one, else the standard one."""
    from openwakeword.model import Model
    path = path or personal()
    if path is None:
        return Model(wakeword_models=["hey_jarvis"], inference_framework="onnx"), "hey_jarvis"
    return Model(wakeword_models=[str(path)], inference_framework="onnx"), Path(path).stem


def read_wav(path) -> np.ndarray:
    with wave.open(str(path), "rb") as f:
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)


def write_wav(path, audio):
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(RATE)
        f.writeframes(np.clip(np.asarray(audio) * 32768.0, -32768, 32767).astype(np.int16).tobytes())


def score_file(path, model_and_key) -> float:
    """The best score the model gives anywhere in one recording."""
    model, key = model_and_key
    model.reset()
    audio = np.concatenate([np.zeros(RATE, np.int16), read_wav(path), np.zeros(RATE // 2, np.int16)])
    return max(float(model.predict(audio[i:i + BLOCK])[key]) for i in range(0, len(audio) - BLOCK + 1, BLOCK))


def record(mic, minutes=10.0, takes=TAKES, say=print, pause=time.sleep):
    """The same mic lift as live listening (enrol.GainedStream), so the model learns the level it will hear."""
    from . import enrol
    name = identity.name()
    positive, negative = train_dir() / "positive", train_dir() / "negative"
    with mic.listen("float32") as raw:
        stream = enrol.GainedStream(raw)
        say(f"\nPART 1: say \"hey {name}\" {takes} times, once after each 'Speak now'.")
        done = len(list(positive.glob("*.wav")))
        misses = 0
        while done < takes and misses < 5:
            say(f"[{done + 1}/{takes}] Say \"hey {name}\" {HOW[done % len(HOW)]}. Quiet first...")
            pause(0.3)
            room = enrol.measure_noise(stream)
            say("      Speak now!")
            audio = enrol.record_phrase(stream, ambient=room, end_quiet=0.6)
            if len(audio) < RATE * 0.3:
                misses += 1
                say("      I heard nothing. Again, a bit closer.")
                continue
            misses = 0
            write_wav(positive / f"{int(time.time() * 1000)}.wav", audio)
            done += 1
        if done < takes:
            raise RuntimeError("I could not hear you. Check the microphone with .\\run.ps1 -Mode mic, then run this again.")
        if minutes > 0:
            say(f"\nPART 2: turn the TV or a video on as you normally have it, and do NOT say \"{name}\" for {minutes:g} minutes. "
                "Ordinary talk is good. Press Ctrl+C to stop early (at least 2 minutes).")
            pause(5)
            for minute in range(int(np.ceil(minutes))):
                try:
                    blocks = [np.array(stream.read(1024)[0], dtype=np.float32).reshape(-1) for _ in range(int(60 * RATE / 1024))]
                except KeyboardInterrupt:
                    break
                write_wav(negative / f"room-{int(time.time())}-{minute}.wav", np.concatenate(blocks))
                say(f"      {minute + 1} of {int(np.ceil(minutes))} minutes")


def package() -> Path:
    """One zip for Kaggle: your recordings and the name. Nothing else of yours is in it."""
    out = train_dir() / "wake-recordings.zip"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for folder in ("positive", "negative"):
            for f in sorted((train_dir() / folder).glob("*.wav")):
                z.write(f, f"{folder}/{f.name}")
        z.writestr("meta.json", json.dumps({"name": identity.name(), "slug": slug()}))
    return out


def install(zip_path, say=print) -> Path:
    """Copy the trained model in, and score your own recordings with the old and the new model."""
    with zipfile.ZipFile(zip_path) as z:
        wanted = f"{slug()}.onnx"
        names = {Path(n).name: n for n in z.namelist()}
        if wanted not in names:
            raise RuntimeError(f"{zip_path} has no {wanted}. It was trained for another name than {identity.name()}.")
        model_dir().mkdir(parents=True, exist_ok=True)
        target = model_dir() / wanted
        target.write_bytes(z.read(names[wanted]))  # one file by its own name: nothing else in the zip is written
        if "report.json" in names:
            say("Kaggle's own test: " + z.read(names["report.json"]).decode("utf-8", "replace"))
    clips = sorted((train_dir() / "positive").glob("*.wav"))
    if clips:
        rows = [("your model", listener_model(target))] + ([] if identity.is_custom() else [("standard model", listener_model_standard())])
        for label, model in rows:
            heard = sum(score_file(c, model) >= config.WAKE_THRESHOLD for c in clips)
            say(f"{label}: heard {heard} of your {len(clips)} recordings")
    say(f"Installed {target.name}. Restart Jarvis. To undo:  .\\run.ps1 -Mode wakeword -Remove")
    return target


def listener_model_standard():
    from openwakeword.model import Model
    return Model(wakeword_models=["hey_jarvis"], inference_framework="onnx"), "hey_jarvis"


def soak(minutes, mic, say=print, clock=time.monotonic) -> int:
    """Count how often the wake model alone would wake him. Run it with the TV on and nobody calling him."""
    from .gain import AutoGain
    model, key = listener_model()
    gain, streak, wakes, deaf_until = AutoGain(), 0, 0, 0.0
    end = clock() + minutes * 60
    say(f"Listening for {minutes:g} minutes with the model '{key}'. Do not call him. Ctrl+C stops.")
    try:
        with mic.listen("int16") as stream:
            while clock() < end:
                block = np.asarray(stream.read(BLOCK)[0], dtype=np.int16).reshape(-1)
                score = float(model.predict(gain.apply(block))[key])
                streak = streak + 1 if score >= config.WAKE_THRESHOLD else 0
                if (streak >= config.WAKE_FRAMES or score >= config.WAKE_STRONG) and clock() >= deaf_until:
                    wakes, deaf_until = wakes + 1, clock() + 5
                    say(f"  {time.strftime('%H:%M:%S')} woke (score {score:.2f})")
    except KeyboardInterrupt:
        say("Stopped early.")
    say(f"False wakes: {wakes}. The target is 0 in 120 minutes.")
    return wakes


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="python -m jarvis.wakemodel")
    parser.add_argument("--install")
    parser.add_argument("--soak", type=float, default=0)
    parser.add_argument("--minutes", type=float, default=10)
    parser.add_argument("--remove", action="store_true")
    args = parser.parse_args(argv)
    identity.filter_console()
    if args.remove:
        shutil.rmtree(model_dir(), ignore_errors=True)
        print("Removed. Restart Jarvis to use the standard wake word.")
        return 0
    try:
        if args.install:
            install(args.install)
            return 0
        from .mic import SharedMic
        mic = SharedMic().start()
        try:
            if args.soak:
                return 1 if soak(args.soak, mic) else 0
            record(mic, args.minutes)
        finally:
            mic.close()
    except (RuntimeError, OSError, zipfile.BadZipFile) as err:
        print(err)
        return 1
    print(f"\nDone. The file to upload to Kaggle:\n  {package()}\nThe next steps are in WAKEWORD.md.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
