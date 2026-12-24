"""One line per Live turn in data/live-turns.csv: how long until you heard something, and how long the whole turn took.

No words are stored. Seconds are counted from your last transcribed word. "round trips" = how often Gemini asked for tools."""
import time
from pathlib import Path

from . import config

FILE = "live-turns.csv"
HEADER = "time,route,first_sound_s,total_s,tool_round_trips,tools"


def new(words_at: float) -> dict:
    return {"words": words_at, "first": None, "end": None, "trips": 0, "tools": [], "route": "gemini", "closed": False, "tool_done": None}


def write(turn, say=print, now=None) -> None:
    if not turn or (turn["first"] is None and not turn["trips"]):
        return
    first = "" if turn["first"] is None else f"{max(0.0, turn['first'] - turn['words']):.2f}"
    total = "" if turn["end"] is None and turn["first"] is None else f"{max(0.0, (turn['end'] or turn['first']) - turn['words']):.2f}"
    # WHY: tools ran and nothing was heard after them: "On it." is not the end of the answer, so log the real time
    unanswered = now is not None and turn["trips"] and (turn["end"] is None or (turn.get("tool_done") or 0) > turn["end"])
    if unanswered:
        total = f"{max(0.0, now - turn['words']):.2f}"
    say(f"[live] turn: first sound {first or '-'} s, total {total or '-'} s, {turn['trips']} tool round trips" + (" (no answer was spoken)" if unanswered else "")
        + (f" ({', '.join(turn['tools'])})" if turn["tools"] else ""))
    try:
        path = Path(config.DATA_DIR) / FILE
        path.parent.mkdir(parents=True, exist_ok=True)
        new_file = not path.exists()
        with open(path, "a", encoding="utf-8") as f:
            if new_file:
                f.write(HEADER + "\n")
            f.write(",".join([time.strftime("%Y-%m-%d %H:%M:%S"), turn["route"], first, total, str(turn["trips"]), " ".join(turn["tools"])]) + "\n")
    except OSError:
        pass
