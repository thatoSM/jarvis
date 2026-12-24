"""`.\run.ps1 -Mode enrol`: teach Jarvis your voice so that TV and other people are ignored.

You read 8 short sentences into the microphone (about 2 minutes). Each recording becomes one voiceprint (256 numbers)
saved in data\voiceprint.npz. Nothing leaves your PC. Run it again any time to start over, e.g. after changing microphone.
Tip: say them the way you normally talk to Jarvis (same distance, same volume).

The recordings are also kept in data\\enrol-audio (on your PC only, never committed) so the live check can be replayed:
    python -m unittest discover -s tests -p "test_replay_1223.py" -k RecordedVoice
`python -m jarvis.enrol --video` records 10 s of a playing video there too, for the "a video must stay out" half."""
import sys
import time
import wave
from pathlib import Path

import numpy as np

from . import identity, config, speakerid

PHRASES = [
    "Hey Jarvis, what time is it?",
    "Open the calculator and tell me the weather.",
    "Jarvis, remind me to study for my exam tomorrow.",
    "Search the web for how a robot arm works.",
    "What is in my notes about physics and maths?",
    "Hey Jarvis, tell me something interesting about the moon.",
    "Jarvis, set a timer for ten minutes.",
    "Hey Jarvis, what is the date today?",
]
MIN_VOICED = 0.8  # seconds of speech needed in one recording
MAX_SECONDS = 9.0
NOISE_SECONDS = 1.0
VIDEO_SECONDS = 10.0


def audio_dir():
    return config.DATA_DIR / "enrol-audio"


def save_wav(path, audio):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with wave.open(str(path), "wb") as f:
        f.setnchannels(1)
        f.setsampwidth(2)
        f.setframerate(speakerid.RATE)
        f.writeframes(np.clip(np.asarray(audio) * 32768.0, -32768, 32767).astype(np.int16).tobytes())


def load_wav(path):
    with wave.open(str(path), "rb") as f:
        return np.frombuffer(f.readframes(f.getnframes()), dtype=np.int16).astype(np.float32) / 32768.0


def _rms(block):
    return float(np.sqrt(np.mean(np.asarray(block, dtype=np.float32) ** 2))) if len(block) else 0.0


class GainedStream:
    """Wraps the mic stream and runs the same AutoGain that live listening uses (jarvis/gain.py), so the voiceprint is made from
    audio at the same level the live check will see. WHY: enrolment used the raw quiet mic while live used a 12-16x lifted one."""

    def __init__(self, stream, gain=None):
        from .gain import AutoGain
        self.stream = stream
        self.gain = gain or AutoGain(block_seconds=speakerid.FRAME / speakerid.RATE)
        self.raw = []  # what the mic gave, before the gain: the replay test runs the live path on it

    def read(self, n):
        data, overflow = self.stream.read(n)
        self.raw.append(np.array(data, dtype=np.float32).reshape(-1))
        pcm = np.clip(np.asarray(data, dtype=np.float32).reshape(-1) * 32768.0, -32768, 32767).astype(np.int16)
        return (self.gain.apply(pcm).astype(np.float32) / 32768.0).reshape(-1, 1), overflow


def level_bar(level, width=30, full=0.25):
    """Text bar for a 0-1 level: [#######-----------]. `full` is the level that fills it (speech after gain is about 0.05-0.3)."""
    filled = int(round(min(1.0, level / full) * width))
    return "[" + "#" * filled + "-" * (width - filled) + "]"


def measure_noise(stream, seconds=NOISE_SECONDS, on_level=None):
    """Listen to the quiet room BEFORE we say 'Speak now', so none of your sentence is spent on measuring. Returns the median level."""
    levels = []
    for _ in range(int(seconds * speakerid.RATE / speakerid.FRAME)):
        levels.append(_rms(stream.read(speakerid.FRAME)[0]))
        if on_level:
            on_level(levels[-1])
    return float(np.median(levels))


def record_phrase(stream, patience=6.0, end_quiet=1.0, ambient=None, on_level=None):
    """One recording: waits up to `patience` s for you to start, stops after `end_quiet` s of quiet. Returns float32 audio.
    `ambient` is the room level measured earlier by measure_noise (the start level is 3x that, so a quiet mic and a noisy room
    both work). Without it the room is measured here first (old behaviour)."""
    frames = []
    if ambient is None:
        ambient = measure_noise(stream)
    start_level = max(0.002, 3.0 * ambient)
    waited = spoke = quiet = 0.0
    t_frame = speakerid.FRAME / speakerid.RATE
    while True:
        block = np.asarray(stream.read(speakerid.FRAME)[0], dtype=np.float32).reshape(-1)
        level = _rms(block)
        if on_level:
            on_level(level)
        loud = level >= start_level
        if not spoke:
            waited += t_frame
            if loud:
                spoke = t_frame
                frames.append(block)
            elif waited >= patience:
                return np.zeros(0, dtype=np.float32)
            continue
        frames.append(block)
        spoke += t_frame
        quiet = 0.0 if loud else quiet + t_frame
        if quiet >= end_quiet or spoke >= MAX_SECONDS:
            return np.concatenate(frames)


def enrol(mic, embedder, log=print, phrases=PHRASES, save=True, pause=time.sleep, bar=None, keep=None):
    """Record every phrase (repeating a bad one up to 3 times), save the voiceprint, return (embeddings, threshold)."""
    embeddings, recordings = [], []
    log(f"\nI will show {len(phrases)} sentences. Read each one out loud after you see 'Speak now'.\n")
    bar = bar if bar is not None else (lambda text: print(text, end="\r", flush=True))  # \r redraws the same line
    with mic.listen("float32") as raw:
        stream = GainedStream(raw)
        for i, text in enumerate(phrases, 1):
            for attempt in range(3):
                log(f"[{i}/{len(phrases)}] Say:  \"{text}\"")
                pause(0.3)
                log("      Measuring the room, stay quiet for a second ...")
                ambient = measure_noise(stream, on_level=lambda lv: bar("      " + level_bar(lv)))
                stream.raw = []
                log("      Speak now!" + " " * 40)  # only after the noise is measured, so nothing you say is lost
                audio = record_phrase(stream, ambient=ambient, on_level=lambda lv: bar("      " + level_bar(lv)))
                bar(" " * 40)
                voiced = speakerid.voiced_only(audio)[1]
                vec = embedder.embed(audio) if voiced >= MIN_VOICED else None
                if vec is not None:
                    embeddings.append(vec)
                    recordings.append(np.concatenate(stream.raw))
                    log(f"      got it ({voiced:.1f} s of speech)\n")
                    break
                log(f"      too short or too quiet ({voiced:.1f} s of speech, need {MIN_VOICED}). Speak a bit closer and read the whole sentence. Trying again.\n")
            else:
                raise RuntimeError("I could not hear you three times in a row. Check the microphone in Windows Settings > System > Sound > Input, then run enrol again.")
    emb = np.stack(embeddings)
    threshold = config.SPEAKER_THRESHOLD or speakerid.choose_threshold(emb)
    if save:
        path = speakerid.save_voiceprint(emb, threshold=threshold)
        if keep is not None:
            for old in Path(keep).glob("me-*.wav"):
                old.unlink()
            for i, audio in enumerate(recordings):
                save_wav(Path(keep) / f"me-{i}.wav", audio)
        log(f"Saved your voiceprint to {path}\nThreshold {threshold:.2f}. Start Jarvis as usual: other voices are now ignored.")
    return emb, threshold


def record_video(mic, seconds=VIDEO_SECONDS, path=None, log=print):
    """Record the room while a video plays (you stay quiet): the replay test checks that the live lock keeps it out."""
    log(f"Play a YouTube video where someone talks, and stay quiet. Recording {seconds:g} s ...")
    with mic.listen("float32") as stream:
        audio = np.concatenate([np.array(stream.read(speakerid.FRAME)[0], dtype=np.float32).reshape(-1)
                                for _ in range(int(seconds * speakerid.RATE / speakerid.FRAME))])
    path = Path(path or audio_dir() / "other.wav")
    save_wav(path, audio)
    log(f"Saved to {path} (on this PC only).")


def main():
    identity.filter_console()
    from .mic import SharedMic
    if "--video" in sys.argv[1:]:
        mic = SharedMic().start()
        try:
            record_video(mic)
        finally:
            mic.close()
        return
    try:
        embedder = speakerid.Embedder()
    except Exception as err:
        sys.exit(f"Could not load the speaker model ({type(err).__name__}: {err}).\nRun .\\setup.ps1 again (it installs sherpa-onnx and downloads the 26 MB model).")
    mic = SharedMic().start()
    try:
        enrol(mic, embedder, keep=audio_dir())
    except RuntimeError as err:
        sys.exit(str(err))
    finally:
        mic.close()


if __name__ == "__main__":
    main()
