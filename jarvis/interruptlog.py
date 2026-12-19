"""One JSON line per reply in data/interruptions.jsonl: how it ended and, if something cut it short, WHAT did it.
Why it exists: "the 2nd answer often gets cut off" could be his own echo, the TV, a wake word, a crash in the voice or the model.
Guessing does not settle that; this file does. Each line has: time, turn (reply number since Jarvis started), outcome
(finished / interrupted / error), trigger (wake-word / voice / answer-over-question / error text), and the numbers behind it:
mic level, wake score + streak, voice-detector probability, echo level he needed to beat, speaker level, how long he had
been speaking, how many sentences were heard. Open it in Notepad; paste the lines around a cut-off to find the cause."""
import json
import os
import time
from pathlib import Path

from . import config

PATH = Path(os.getenv("JARVIS_INTERRUPT_LOG") or config.ROOT / "data" / "interruptions.jsonl")
_turn = 0


def next_turn():
    global _turn
    _turn += 1
    return _turn


def log(outcome, trigger=None, details=None, path=None, **fields):
    """Never raises."""
    row = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "turn": _turn, "outcome": outcome, "trigger": trigger}
    row.update({k: v for k, v in fields.items() if v is not None})
    if details:
        row["details"] = {k: (round(v, 4) if isinstance(v, float) else v) for k, v in details.items()}
    try:
        path = Path(path or PATH)
        path.parent.mkdir(parents=True, exist_ok=True)
        with open(path, "a", encoding="utf-8") as f:
            f.write(json.dumps(row) + "\n")
    except OSError as err:
        print(f"(interruption log failed: {err})")
    return row
