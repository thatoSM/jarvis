"""`.\run.ps1 -Mode enrol`: teach Jarvis your voice so that TV and other people are ignored.

You read 8 short sentences into the microphone (about 2 minutes). Each recording becomes one voiceprint (256 numbers)
saved in data\voiceprint.npz. Nothing leaves your PC. Run it again any time to start over, e.g. after changing microphone.
Tip: say them the way you normally talk to Jarvis (same distance, same volume)."""
import sys
import time

import numpy as np

from . import config, speakerid

PHRASES = [
    "Hey Jarvis, what time is it?",
    "Open the calculator and tell me the weather.",
    "Jarvis, remind me to study for my exam tomorrow.",
    "Search the web for how a robot arm works.",
    "What is in my notes about HoloLab and StudyStash?",
    "Hey Jarvis, tell me something interesting about the moon.",
    "Jarvis, set a timer for ten minutes.",
    "Hey Jarvis, what is the date today?",
]
MIN_VOICED = 1.2  # seconds of speech needed in one recording
MAX_SECONDS = 9.0
NOISE_SECONDS = 1.0


def _rms(block):
    return float(np.sqrt(np.mean(np.asarray(block, dtype=np.float32) ** 2))) if len(block) else 0.0


def record_phrase(stream, patience=6.0, end_quiet=1.0):
    """One recording: waits up to `patience` s for you to start, stops after `end_quiet` s of quiet. Returns float32 audio.
    The start level is learnt from the room itself (1 s of quiet first), so a quiet mic and a noisy room both work."""
    frames = []
    ambient = [_rms(stream.read(speakerid.FRAME)[0]) for _ in range(int(NOISE_SECONDS * speakerid.RATE / speakerid.FRAME))]
    start_level = max(0.002, 3.0 * float(np.median(ambient)))
    waited = spoke = quiet = 0.0
    t_frame = speakerid.FRAME / speakerid.RATE
    while True:
        block = np.asarray(stream.read(speakerid.FRAME)[0], dtype=np.float32).reshape(-1)
        loud = _rms(block) >= start_level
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


def enrol(mic, embedder, log=print, phrases=PHRASES, save=True, pause=time.sleep):
    """Record every phrase (repeating a bad one up to 3 times), save the voiceprint, return (embeddings, threshold)."""
    embeddings = []
    log(f"\nI will show {len(phrases)} sentences. Read each one out loud after you see 'Speak now'.\n")
    with mic.listen("float32") as stream:
        for i, text in enumerate(phrases, 1):
            for attempt in range(3):
                log(f"[{i}/{len(phrases)}] Say:  \"{text}\"")
                pause(0.3)
                log("      ... quiet for a second, then ...  Speak now!")
                audio = record_phrase(stream)
                voiced = speakerid.voiced_only(audio)[1]
                vec = embedder.embed(audio) if voiced >= MIN_VOICED else None
                if vec is not None:
                    embeddings.append(vec)
                    log(f"      got it ({voiced:.1f} s of speech)\n")
                    break
                log(f"      too short or too quiet ({voiced:.1f} s of speech, need {MIN_VOICED}). Speak a bit closer and read the whole sentence. Trying again.\n")
            else:
                raise RuntimeError("I could not hear you three times in a row. Check the microphone in Windows Settings > System > Sound > Input, then run enrol again.")
    emb = np.stack(embeddings)
    threshold = config.SPEAKER_THRESHOLD or speakerid.choose_threshold(emb)
    if save:
        path = speakerid.save_voiceprint(emb, threshold=threshold)
        log(f"Saved your voiceprint to {path}\nThreshold {threshold:.2f}. Start Jarvis as usual: other voices are now ignored.")
    return emb, threshold


def main():
    from .mic import SharedMic
    try:
        embedder = speakerid.Embedder()
    except Exception as err:
        sys.exit(f"Could not load the speaker model ({type(err).__name__}: {err}).\nRun .\\setup.ps1 again (it installs sherpa-onnx and downloads the 26 MB model).")
    mic = SharedMic().start()
    try:
        enrol(mic, embedder)
    except RuntimeError as err:
        sys.exit(str(err))
    finally:
        mic.close()


if __name__ == "__main__":
    main()
