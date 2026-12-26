"""Train YOUR wake word on Kaggle's free GPU (it also runs on a CPU, more slowly). Steps: WAKEWORD.md.

Input: the zip made by  .\\run.ps1 -Mode wakeword  (positive/*.wav = you saying the phrase, negative/*.wav = your room and TV).
Output: <slug>.zip with <slug>.onnx (an openWakeWord model) and report.json.

What it learns from:
  yes: your recordings, each copied many times with other loudness, speed, echo and room noise; and Piper voices saying the phrase
  no:  your room and TV; Piper voices saying things that sound like it; openWakeWord's public speech/music/noise features

openWakeWord turns sound into 16 x 96 numbers per 2 seconds; only the small last step is trained here.
Its public features are CC BY-NC-SA 4.0, so a model trained with them is for personal, non-commercial use."""
import argparse
import io
import json
import os
import random
import subprocess
import sys
import urllib.request
import wave
import zipfile
from pathlib import Path

import numpy as np

RATE, WINDOW, BLOCK = 16000, 32000, 1280
FRAMES = 16  # embeddings in one window
FEATURES = "https://huggingface.co/datasets/davidscripka/openwakeword_features/resolve/main/"
NEAR_MISSES = ["hey", "hey there", "hey James", "hey Travis", "hey Charles", "okay", "they are just", "say service", "a harvest",
               "hey buddy", "hey guys", "what is the time", "play the next one", "turn it off", "see you later"]
WARM, STRONG, NEEDED = 0.5, 0.6, 2  # the listener's own rule (WAKE_THRESHOLD, WAKE_STRONG, WAKE_FRAMES)
FA_TARGET = 0.5  # false wakes an hour on public audio while choosing the threshold


# ---------- audio ----------
def read_wav(path_or_file) -> np.ndarray:
    with wave.open(path_or_file if hasattr(path_or_file, "read") else str(path_or_file), "rb") as f:
        audio = np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16)
        rate = f.getframerate()
    return resample(audio, rate / RATE) if rate != RATE else audio


def resample(audio, step) -> np.ndarray:
    """step > 1 = shorter and higher. Good enough for copies of a two-word phrase."""
    return np.interp(np.arange(0, len(audio) - 1, step), np.arange(len(audio)), audio).astype(np.int16)


def trim(audio) -> np.ndarray:
    """Cut the quiet before and after the words."""
    size = 320
    levels = np.array([np.abs(audio[i:i + size].astype(np.float32)).mean() for i in range(0, max(1, len(audio) - size), size)])
    loud = np.flatnonzero(levels > max(100.0, levels.max() * 0.12))
    if not len(loud):
        return audio
    return audio[max(0, loud[0] * size - 800):min(len(audio), (loud[-1] + 1) * size + 1600)]


def variant(voice, noise, rng) -> np.ndarray:
    """One 2 s window with the phrase ending near its end, where the listener is when it must wake."""
    speech = resample(voice, rng.uniform(0.88, 1.14)).astype(np.float32)
    if rng.random() < 0.5:  # a small room: a few fading echoes
        echo = np.zeros(int(RATE * rng.uniform(0.05, 0.25)), dtype=np.float32)
        echo[0] = 1.0
        for _ in range(12):
            at = rng.randrange(1, len(echo))
            echo[at] += rng.uniform(-0.35, 0.35) * (1 - at / len(echo))
        speech = np.convolve(speech, echo)[:len(speech) + len(echo) // 2]
    speech *= rng.uniform(0.3, 1.8)
    window = np.zeros(WINDOW, dtype=np.float32)
    end = WINDOW - rng.randrange(0, int(RATE * 0.25))
    part = speech[-end:]
    window[end - len(part):end] = part
    if noise is not None and len(noise) > WINDOW and rng.random() < 0.85:
        at = rng.randrange(0, len(noise) - WINDOW)
        room = noise[at:at + WINDOW].astype(np.float32)
        level = np.sqrt(np.mean(speech ** 2)) / (np.sqrt(np.mean(room ** 2)) + 1.0)
        window += room * level * 10 ** (-rng.uniform(0, 25) / 20)  # the voice 0 to 25 dB louder than the room
    return np.clip(window, -32768, 32767).astype(np.int16)


# ---------- input ----------
def load_input(folder: Path, work: Path):
    """Kaggle unzips an uploaded zip by itself, so both a folder and a zip are accepted."""
    zips = sorted(folder.rglob("wake-recordings.zip")) if folder.is_dir() else [folder]
    if zips:
        with zipfile.ZipFile(zips[0]) as z:
            z.extractall(work / "recordings")  # your own zip, made by jarvis/wakemodel.py
        folder = work / "recordings"
    metas = sorted(folder.rglob("meta.json"))
    if not metas:
        raise SystemExit(f"No recordings found under {folder}. Add your wake-recordings.zip as the notebook's dataset.")
    meta = json.loads(metas[0].read_text(encoding="utf-8"))
    root = metas[0].parent
    positives = [read_wav(p) for p in sorted((root / "positive").glob("*.wav"))]
    negatives = [read_wav(p) for p in sorted((root / "negative").glob("*.wav"))]
    if len(positives) < 10:
        raise SystemExit(f"Only {len(positives)} recordings of the phrase. Record at least 10 (30 is better).")
    return meta, positives, negatives


def synthetic(name, work: Path, count: int, rng):
    """(phrase clips, near-miss clips) from Piper's 900-speaker English voice."""
    from piper import PiperVoice, SynthesisConfig
    voice_name = "en_US-libritts_r-medium"
    subprocess.run([sys.executable, "-m", "piper.download_voices", voice_name, "--data-dir", str(work)], check=True)
    voice = PiperVoice.load(work / f"{voice_name}.onnx")
    speakers = voice.config.num_speakers

    def say(text):
        settings = SynthesisConfig(speaker_id=rng.randrange(speakers), length_scale=rng.uniform(0.8, 1.35),
                                   noise_scale=rng.uniform(0.5, 1.0), noise_w_scale=rng.uniform(0.6, 1.0))
        chunks = list(voice.synthesize(text, syn_config=settings))
        audio = np.concatenate([c.audio_int16_array for c in chunks])
        return trim(resample(audio, chunks[0].sample_rate / RATE))

    others = NEAR_MISSES + [name, f"hey {name[:max(2, len(name) // 2)]}", f"they {name}"]
    return [say(f"Hey {name}.") for _ in range(count)], [say(rng.choice(others)) for _ in range(count)]


def npy_start(url, megabytes):
    """The first rows of a huge .npy on the web, without downloading the rest."""
    request = urllib.request.Request(url, headers={"Range": f"bytes=0-{megabytes * 1024 * 1024 - 1}", "User-Agent": "train-wake"})
    with urllib.request.urlopen(request, timeout=600) as response:
        return npy_rows(response.read())


def npy_rows(data: bytes):
    stream = io.BytesIO(data)
    version = np.lib.format.read_magic(stream)
    header = np.lib.format.read_array_header_1_0 if version == (1, 0) else np.lib.format.read_array_header_2_0
    shape, _order, dtype = header(stream)
    row = int(np.prod(shape[1:])) * dtype.itemsize
    rows = min(shape[0], (len(data) - stream.tell()) // row)
    return np.frombuffer(data, dtype=dtype, count=rows * int(np.prod(shape[1:])), offset=stream.tell()).reshape(rows, *shape[1:])


def public_negatives(megabytes):
    """(training windows (N,16,96), a long stretch (M,96) to count false wakes on)."""
    train = npy_start(FEATURES + "openwakeword_features_ACAV100M_2000_hrs_16bit.npy", megabytes)
    return train.astype(np.float32), npy_start(FEATURES + "validation_set_features.npy", 1000).astype(np.float32)


# ---------- features ----------
def embed(features, windows) -> np.ndarray:
    out = [features.embed_clips(np.stack(windows[i:i + 256]), batch_size=256) for i in range(0, len(windows), 256)]
    return np.concatenate(out).astype(np.float32)


def stream_of(features, audio) -> np.ndarray:
    """(frames, 96) for a long recording, a minute at a time."""
    minutes = [audio[i:i + 60 * RATE] for i in range(0, len(audio), 60 * RATE)]
    return np.concatenate([features.embed_clips(m[None, :])[0] for m in minutes if len(m) >= WINDOW]).astype(np.float32)


def windows_of(stream, step=1) -> np.ndarray:
    if len(stream) < FRAMES:
        return np.zeros((0, FRAMES, 96), dtype=np.float32)
    views = np.lib.stride_tricks.sliding_window_view(stream, (FRAMES, 96))[::step, 0]
    return np.ascontiguousarray(views)


# ---------- the small model ----------
def build():
    from torch import nn
    return nn.Sequential(nn.Flatten(), nn.Linear(FRAMES * 96, 128), nn.LayerNorm(128), nn.ReLU(), nn.Dropout(0.2),
                         nn.Linear(128, 128), nn.LayerNorm(128), nn.ReLU(), nn.Linear(128, 1))


def scores(model, windows) -> np.ndarray:
    """Raw answers before the sigmoid."""
    import torch
    model.eval()
    device = next(model.parameters()).device
    with torch.no_grad():
        out = [model(torch.from_numpy(np.ascontiguousarray(windows[i:i + 4096])).to(device)).cpu().numpy()[:, 0]
               for i in range(0, len(windows), 4096)]
    return np.concatenate(out) if out else np.zeros(0)


def fit(positive, negative, steps=6000, seed=1):
    import torch
    from torch import nn
    torch.manual_seed(seed)
    device = "cuda" if torch.cuda.is_available() else "cpu"
    model = build().to(device)
    optimiser = torch.optim.AdamW(model.parameters(), lr=1e-3, weight_decay=1e-2)
    schedule = torch.optim.lr_scheduler.CosineAnnealingLR(optimiser, steps)
    loss = nn.BCEWithLogitsLoss(reduction="none")
    rng = np.random.default_rng(seed)
    hard = np.arange(len(negative))
    for step in range(steps):
        if step and step % 1000 == 0:  # go back to the negatives it gets wrong
            wrong = np.argsort(scores(model, negative))[::-1]
            hard = wrong[:max(512, len(negative) // 50)]
        model.train()
        p = rng.integers(0, len(positive), 128)
        n = np.concatenate([rng.integers(0, len(negative), 384), rng.choice(hard, 128)])
        x = torch.from_numpy(np.concatenate([positive[p], negative[np.sort(n)]])).to(device)
        y = torch.cat([torch.ones(128, 1), torch.zeros(512, 1)]).to(device)
        # a false wake is worse than a missed one, more so as training goes on
        weight = torch.where(y > 0, 1.0, 1.0 + 4.0 * step / steps)
        optimiser.zero_grad()
        (loss(model(x), y) * weight).mean().backward()
        optimiser.step()
        schedule.step()
    return model


def wakes(probabilities) -> int:
    """How often the listener would wake on this run of scores (two warm in a row, or one strong; then 3 s deaf)."""
    count, streak, deaf = 0, 0, -1
    for i, p in enumerate(probabilities):
        streak = streak + 1 if p >= WARM else 0
        if (streak >= NEEDED or p >= STRONG) and i > deaf:
            count, deaf = count + 1, i + 37
    return count


def shifted(raw, threshold):
    """Scores after moving the model so that `threshold` becomes 0.5."""
    return 1 / (1 + np.exp(-(raw - np.log(threshold / (1 - threshold)))))


def choose_threshold(raw_stream, hours) -> float:
    for threshold in (0.5, 0.7, 0.8, 0.9, 0.95, 0.98, 0.99, 0.995, 0.999):
        if wakes(shifted(raw_stream, threshold)) / max(hours, 1e-9) <= FA_TARGET:
            return threshold
    return 0.999


def export(model, threshold, path: Path):
    import torch
    from torch import nn
    with torch.no_grad():
        model[-1].bias -= float(np.log(threshold / (1 - threshold)))  # the listener keeps its usual 0.5
    whole = nn.Sequential(model, nn.Sigmoid()).cpu().eval()
    try:
        torch.onnx.export(whole, torch.zeros(1, FRAMES, 96), str(path), input_names=["x"], output_names=["score"], dynamo=False)
    except TypeError:  # an older torch has no `dynamo`
        torch.onnx.export(whole, torch.zeros(1, FRAMES, 96), str(path), input_names=["x"], output_names=["score"])


def recall(path: Path, clips) -> float:
    """Exactly what the listener does, on recordings the training never saw."""
    from openwakeword.model import Model
    model = Model(wakeword_models=[str(path)], inference_framework="onnx")
    heard = 0
    for clip in clips:
        model.reset()
        audio = np.concatenate([np.zeros(RATE * 2, np.int16), clip, np.zeros(RATE, np.int16)])
        got = [float(model.predict(audio[i:i + BLOCK])[path.stem]) for i in range(0, len(audio) - BLOCK + 1, BLOCK)]
        heard += wakes(got) > 0
    return heard / len(clips)


def train(meta, positives, negatives, out: Path, features, public=None, spoken=None, copies=200, steps=6000, seed=1):
    rng = random.Random(seed)
    held = positives[::5]  # never trained on: the honest test
    kept = [trim(p) for i, p in enumerate(positives) if i % 5]
    room = np.concatenate(negatives) if negatives else None
    cut = int(len(room) * 0.75) if room is not None else 0
    noise = room[:cut] if room is not None else None
    print(f"{len(kept)} recordings to learn from, {len(held)} kept for testing, "
          f"{0 if room is None else len(room) / RATE / 60:.1f} minutes of your room")

    said, near = spoken or ([], [])
    yes = [variant(clip, noise, rng) for clip in kept for _ in range(copies)]
    yes += [variant(clip, noise, rng) for clip in said]
    no = [variant(clip, noise, rng) for clip in near]
    # your words cut in half must not wake him
    no += [variant(clip[:int(len(clip) * rng.uniform(0.3, 0.55))], noise, rng) for clip in kept for _ in range(10)]
    positive = embed(features, yes)
    negative = [embed(features, no)]
    if room is not None and cut > WINDOW:
        negative.append(windows_of(stream_of(features, noise)))
    if public is not None:
        negative.append(public[0])
    negative = np.concatenate(negative)
    print(f"Training on {len(positive)} yes and {len(negative)} no examples...")
    model = fit(positive, negative, steps, seed)

    test_room = stream_of(features, room[cut:]) if room is not None and len(room) - cut >= WINDOW else None
    long = public[1] if public is not None else test_room
    threshold, hours = 0.5, 0.0
    if long is not None:
        hours = len(long) * BLOCK / RATE / 3600
        threshold = choose_threshold(scores(model, windows_of(long)), hours)
    out.mkdir(parents=True, exist_ok=True)
    path = out / f"{meta['slug']}.onnx"
    export(model, threshold, path)
    report = {"name": meta["name"], "recall_on_unseen_recordings": round(recall(path, held), 2), "unseen_recordings": len(held),
              "threshold_moved_to_half": threshold, "hours_tested_for_false_wakes": round(hours, 2),
              "false_wakes_there": None if long is None else wakes(1 / (1 + np.exp(-scores(model.to("cpu"), windows_of(long))))),
              "your_room_unseen_false_wakes": None if test_room is None else
              wakes(1 / (1 + np.exp(-scores(model, windows_of(test_room))))),
              "note": "The real test is on your PC:  .\\run.ps1 -Mode wakeword -Soak 120"}
    (out / "report.json").write_text(json.dumps(report, indent=1), encoding="utf-8")
    bundle = out / f"{meta['slug']}.zip"
    with zipfile.ZipFile(bundle, "w") as z:
        z.write(path, path.name)
        z.write(out / "report.json", "report.json")
    print(json.dumps(report, indent=1))
    print(f"\nDownload this file: {bundle}")
    return report


def install_packages():
    """openWakeWord without its own dependencies: with them, pip picks an old version on today's Python."""
    pip = [sys.executable, "-m", "pip", "install", "-q"]
    subprocess.run([*pip, "--no-deps", "openwakeword==0.6.0"], check=True)
    subprocess.run([*pip, "onnxruntime", "onnx", "piper-tts", "scikit-learn", "tqdm", "requests"], check=True)


def main(argv=None):
    kaggle = Path("/kaggle/input")
    parser = argparse.ArgumentParser()
    parser.add_argument("--input", type=Path, default=kaggle if kaggle.exists() else Path("data/wake-train/wake-recordings.zip"))
    parser.add_argument("--out", type=Path, default=Path("/kaggle/working") if kaggle.exists() else Path("data/wake-train/model"))
    parser.add_argument("--megabytes", type=int, default=1500, help="how much of the public negative features to fetch")
    parser.add_argument("--voices", type=int, default=3000, help="how many synthetic clips of each kind")
    args = parser.parse_args(argv)
    if kaggle.exists() or os.getenv("TRAIN_WAKE_INSTALL"):
        install_packages()
    import openwakeword
    from openwakeword.utils import AudioFeatures
    openwakeword.utils.download_models(model_names=["hey_jarvis"])  # also fetches the two feature models
    args.out.mkdir(parents=True, exist_ok=True)
    work = args.out / "work"
    meta, positives, negatives = load_input(args.input, work)
    spoken = synthetic(meta["name"], work, args.voices, random.Random(7))
    public = public_negatives(args.megabytes)
    features = AudioFeatures(inference_framework="onnx", device="cpu", ncpu=os.cpu_count() or 1)
    train(meta, positives, negatives, args.out, features, public, spoken)


if __name__ == "__main__":
    main()
