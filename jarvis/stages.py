"""Where the time goes in a Live request: one line per request in data/live-stages.csv. No words are stored.

All times are seconds after the end of your words: first tool call, tool done, answer spoken (the moment the answer's first
sound is handed to the player). "local" = done by this PC, "gemini" = Google answered or called the tool.
Read it with:  .\\run.ps1 -Mode latency"""
import statistics
import time
from pathlib import Path

from . import config

FILE = "live-stages.csv"
STAGES = ("first tool call", "tool done", "answer spoken")


def new(end: float) -> dict:
    return {"end": end, "call": None, "done": None, "spoken": None, "route": "gemini", "tool": ""}


def write(stage) -> None:
    if not stage or (stage["call"] is None and stage["spoken"] is None):
        return
    cells = ["" if stage[k] is None else f"{max(0.0, stage[k] - stage['end']):.3f}" for k in ("call", "done", "spoken")]
    try:
        Path(config.DATA_DIR).mkdir(parents=True, exist_ok=True)
        with open(Path(config.DATA_DIR) / FILE, "a", encoding="utf-8") as f:
            f.write(",".join([time.strftime("%Y-%m-%d %H:%M:%S"), stage["route"], stage["tool"], *cells]) + "\n")
    except OSError:
        pass


def worst(values) -> float:
    """The level only the slowest 5% go past."""
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(len(ordered) * 0.95))]


def report(path=None) -> str:
    path = Path(path or Path(config.DATA_DIR) / FILE)
    rows = []
    if path.exists():
        rows = [line.split(",") for line in path.read_text(encoding="utf-8").splitlines() if line.count(",") == 5]
    if not rows:
        return "\nNo Live stage timings yet (data/live-stages.csv fills as you talk to Jarvis in Live)."
    out = ["", "Live requests, seconds after the end of your words", f"{'route':<8}{'stage':<18}{'n':>4}{'typical':>9}{'worst 5%':>10}"]
    for route in sorted({r[1] for r in rows}):
        for index, stage in enumerate(STAGES):
            values = [float(r[3 + index]) for r in rows if r[1] == route and r[3 + index]]
            if values:
                out.append(f"{route:<8}{stage:<18}{len(values):>4}{statistics.median(values):>9.2f}{worst(values):>10.2f}")
    return "\n".join(out)
