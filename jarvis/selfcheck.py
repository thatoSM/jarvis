r"""A quiet daily check when he starts with Windows: microphone, wake word, Gemini, the offline model, disk space. Nothing is said
unless something that worked the last day it was checked does not work now; then it is one sentence. Results: data\selfcheck.json.

  .\run.ps1 -Mode selfcheck     run it now and see every line"""
import json
import sys
import time
import wave

import numpy as np

from . import config, health

RATE = 16000
SILENT = 1e-5  # a working microphone in a quiet room is above this; a muted or unplugged one gives zeros
NAMES = {"mic": "the microphone is silent", "wake": "the wake word test failed", "gemini": "Gemini cannot be reached",
         "ollama": "the offline model is missing", "disk": "the disk is nearly full"}


def file():
    return config.DATA_DIR / "selfcheck.json"


def check_mic():
    """(True/False/None, detail). None = could not be tested, which is never reported as worse."""
    import sounddevice as sd

    from . import micpick
    audio = sd.rec(RATE, samplerate=RATE, channels=1, dtype="float32", device=micpick.device_index())
    sd.wait()
    level = float(np.sqrt(np.mean(np.square(audio))))
    return level > SILENT, f"level {level:.5f}"


def clip():
    """A stored "hey <name>": one of your own recordings, else one made once with the offline voice."""
    mine = sorted((config.DATA_DIR / "wake-train" / "positive").glob("*.wav"))
    if mine:
        return mine[0]
    path = config.DATA_DIR / "selfcheck-hey.wav"
    if not path.exists():
        from . import identity, voices
        chunks = list(voices.load_piper().synthesize(f"Hey {identity.name()}."))
        audio = np.concatenate([c.audio_int16_array for c in chunks]).astype(np.float32)
        rate = chunks[0].sample_rate
        audio = np.interp(np.arange(0, len(audio), rate / RATE), np.arange(len(audio)), audio).astype(np.int16)
        path.parent.mkdir(parents=True, exist_ok=True)
        with wave.open(str(path), "wb") as f:
            f.setnchannels(1)
            f.setsampwidth(2)
            f.setframerate(RATE)
            f.writeframes(audio.tobytes())
    return path


def check_wake():
    from . import identity, wakemodel
    if identity.is_custom() and wakemodel.personal() is None:
        return None, "another name and no trained wake model yet"
    score = wakemodel.score_file(clip(), wakemodel.listener_model())
    return score >= config.WAKE_THRESHOLD, f"score {score:.2f}"


def check_gemini():
    from . import connectivity
    if not config.GEMINI_API_KEY:
        return None, "no key"
    return connectivity.reachable(timeout=3), "network"


def check_ollama():
    from . import ollama_brain, packs
    from .packs import ollama_exe
    if packs.choice() is False or ollama_exe() is None:
        return None, "no offline model on this PC"
    running, installed = ollama_brain.status()
    return (installed, config.OLLAMA_MODEL) if running else (None, "Ollama is not running")


def check_disk():
    problem = health.disk_problem(config.ROOT)
    return not problem, problem or "enough"


CHECKS = {"mic": check_mic, "wake": check_wake, "gemini": check_gemini, "ollama": check_ollama, "disk": check_disk}


def run(checks=None) -> dict:
    results = {}
    for name, check in (checks or CHECKS).items():
        try:
            ok, detail = check()
        except Exception as err:  # a check that cannot run says so; it must never stop him starting
            ok, detail = None, f"{type(err).__name__}"
        results[name] = {"ok": None if ok is None else bool(ok), "detail": str(detail)}
    return results


def worse(before: dict, now: dict) -> list:
    return [name for name, row in now.items() if row["ok"] is False and before.get(name, {}).get("ok") is True]


def sentence(names) -> str:
    said = [NAMES[n] for n in names]
    return "Since yesterday " + (said[0] if len(said) == 1 else ", ".join(said[:-1]) + " and " + said[-1]) + "."


def daily(checks=None, today=None) -> str:
    """Once a day. Returns the sentence to say, or "". "Yesterday" is the last earlier day that was checked."""
    today = today or time.strftime("%Y-%m-%d")
    try:
        last = json.loads(file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        last = {}
    if last.get("day") == today:
        return ""
    now = run(checks)
    before = last.get("results", {})
    bad = worse(before, now)
    # a check that could not run keeps its last answer, so tomorrow still compares with it
    kept = {name: before[name] if row["ok"] is None and name in before else row for name, row in now.items()}
    health.write_json(file(), {"day": today, "results": kept})
    print("[selfcheck] " + ", ".join(f"{n}: {'ok' if r['ok'] else 'not tested' if r['ok'] is None else 'BAD'} ({r['detail']})"
                                    for n, r in now.items()))
    return sentence(bad) if bad else ""


def main() -> int:
    results = run()
    for name, row in results.items():
        print(f"{'ok        ' if row['ok'] else 'not tested' if row['ok'] is None else 'BAD       '}  {name}: {row['detail']}")
    return 1 if any(r["ok"] is False for r in results.values()) else 0


if __name__ == "__main__":
    sys.exit(main())
