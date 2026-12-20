"""Latency log: one JSON line per request in data/latency.log, plus a summary.
Steps: record (seconds of audio captured), transcribe, llm (whole answer, any backend),
wake_to_first_audio ("hey jarvis" heard until the first sound of the reply, wake mode only; includes your own talking time), barge_in_stop (seconds from you talking over him to silence), backchannels (how many "mm-hm"), llm_first_token and llm_first_sentence (Ollama streams, so speech can start before the answer ends), first_speech.
Stage clock (absolute times, so the stages can be added up and checked): wake -> vad_end (you stopped talking and the recorder
noticed) -> transcribe (Whisper) -> llm_first_token -> llm_first_sentence -> first_speech (voice synthesis) -> first sound.
  endpoint = the quiet the recorder waits for before it believes you are done (ENDPOINT_SILENCE, 0 for the F9 key)
  speech_end_to_first_audio = endpoint + (first sound - recorder done): what you really wait; targets: Gemini 2 s, Ollama 3 s.
Read the log with:  python -m jarvis --latency"""
import json
import os
import statistics
import time
from contextlib import contextmanager
from pathlib import Path

LOG_PATH = Path(os.getenv("JARVIS_LATENCY_LOG") or Path(__file__).resolve().parent.parent / "data" / "latency.log")


class Turn:
    """Collects timings for one request."""

    def __init__(self):
        self.steps = {}
        self.backend = None  # "gemini" or "ollama", so the log can be compared per backend
        self.tts = None  # "kokoro" or "piper": compare them with  python -m jarvis.latency --compare
        self.marks = {}  # name -> time.perf_counter() when a stage boundary happened ("wake", "vad_end", "first_audio")
        self.endpoint = 0.0  # seconds of trailing quiet the recorder waited for before "vad_end"

    def set(self, name: str, seconds) -> None:
        if seconds is not None:
            self.steps[name] = round(max(seconds, 0.0), 3)

    def mark(self, name: str, when=None) -> None:
        self.marks[name] = time.perf_counter() if when is None else when

    def derive(self) -> None:
        """Turn the stage marks into steps. Only the ones that were really measured appear."""
        marks, steps = self.marks, self.steps
        if "wake" in marks and "vad_end" in marks:
            self.set("wake_to_vad_end", marks["vad_end"] - marks["wake"])  # includes your own talking time
        if "vad_end" in marks and "first_audio" in marks:
            self.set("vad_end_to_first_audio", marks["first_audio"] - marks["vad_end"])
            self.set("speech_end_to_first_audio", self.endpoint + steps["vad_end_to_first_audio"])
            steps["endpoint"] = round(self.endpoint, 3)

    def stage_line(self) -> str:
        """One readable line after every spoken answer: where the wait went."""
        from . import config  # imported here, not at the top: config reads the environment when first imported
        steps = self.steps
        total = steps.get("speech_end_to_first_audio")
        if total is None:
            return ""
        thinking = steps.get("llm_first_sentence", steps.get("llm", 0.0))
        parts = [("wait for silence", steps.get("endpoint", 0.0)), ("speaker check", steps.get("speaker_check", 0.0)),
                 ("captions/mic", steps.get("to_thinking", 0.0)), ("Whisper", steps.get("transcribe", 0.0)),
                 ("model", thinking), ("voice", steps.get("first_speech", 0.0))]
        parts = [(n, v) for n, v in parts if v or n in ("wait for silence", "Whisper", "model", "voice")]  # only stages that ran
        other = max(total - sum(v for _, v in parts), 0.0)
        text = " + ".join(f"{name} {v:.2f}" for name, v in parts) + (f" + other {other:.2f}" if other >= 0.05 else "")
        target = config.LATENCY_TARGETS.get(self.backend or "")
        verdict = f"  (target {target:g}s: {'OK' if total <= target else 'SLOW'})" if target else ""
        return f"[latency] first sound {total:.2f}s after you stopped = {text}{verdict}"

    @contextmanager
    def step(self, name: str):
        start = time.perf_counter()
        try:
            yield
        finally:
            self.set(name, time.perf_counter() - start)

    def save(self, text: str = "") -> None:
        # What you wait for after you stop talking (confirmation pauses are excluded). When the answer
        # is streamed, speech starts after the first sentence, not after the whole answer.
        self.derive()
        steps = self.steps
        thinking = steps.get("llm_first_sentence", steps.get("llm", steps.get("gemini", 0.0)))
        steps["to_first_word"] = round(steps.get("transcribe", 0.0) + thinking + steps.get("first_speech", 0.0), 3)
        LOG_PATH.parent.mkdir(parents=True, exist_ok=True)
        entry = {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "text": text[:60], "backend": self.backend, "tts": self.tts, "steps": self.steps}
        with open(LOG_PATH, "a", encoding="utf-8") as f:
            f.write(json.dumps(entry) + "\n")


def summary(path: Path = None) -> str:
    path = path or LOG_PATH
    if not path.exists():
        return f"No latency log yet ({path}). Talk to Jarvis first."
    values = {}
    count = 0
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            steps = json.loads(line)["steps"]
        except (ValueError, KeyError):
            continue  # skip a half-written line
        count += 1
        for name, secs in steps.items():
            values.setdefault(name, []).append(secs)
    if not count:
        return "Latency log is empty."
    rows = [f"Latency over {count} requests (seconds)",
            f"{'step':<14}{'n':>4}{'avg':>8}{'median':>8}{'p95':>8}{'max':>8}"]
    order = ["record", "speaker_check", "to_thinking", "transcribe", "gemini", "llm", "llm_first_token", "llm_first_sentence", "confirm", "first_speech", "to_first_word", "endpoint", "vad_end_to_first_audio", "speech_end_to_first_audio", "wake_to_vad_end", "wake_to_first_audio", "barge_in_stop", "backchannels"]
    for name in sorted(values, key=lambda n: order.index(n) if n in order else 99):
        v = sorted(values[name])
        p95 = v[min(len(v) - 1, int(len(v) * 0.95))]
        rows.append(f"{name:<14}{len(v):>4}{statistics.mean(v):>8.2f}{statistics.median(v):>8.2f}{p95:>8.2f}{v[-1]:>8.2f}")
    rows.append(targets(path))
    return "\n".join(rows)


def targets(path: Path = None) -> str:
    """Per backend: how many requests had their first sound within the target (Gemini 2 s, Ollama 3 s)."""
    from . import config
    path = path or LOG_PATH
    groups = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
            total = entry["steps"].get("speech_end_to_first_audio")
        except (ValueError, KeyError):
            continue
        if total is not None:
            groups.setdefault(entry.get("backend") or "unknown", []).append(total)
    if not groups:
        return "\nNo spoken requests with stage timings yet (speech_end_to_first_audio appears after talking to Jarvis by voice)."
    rows = ["", "First sound after you stop talking (seconds), against the target",
            f"{'backend':<10}{'n':>4}{'median':>8}{'p95':>8}{'target':>8}{'within':>9}"]
    for backend in sorted(groups):
        v = sorted(groups[backend])
        target = config.LATENCY_TARGETS.get(backend)
        p95 = v[min(len(v) - 1, int(len(v) * 0.95))]
        within = f"{sum(x <= target for x in v)}/{len(v)}" if target else "-"
        rows.append(f"{backend:<10}{len(v):>4}{statistics.median(v):>8.2f}{p95:>8.2f}{(f'{target:g}' if target else '-'):>8}{within:>9}")
    return "\n".join(rows)


def compare(path: Path = None) -> str:
    """Median seconds per voice engine, side by side. Numbers come only from your own log (your PC)."""
    path = path or LOG_PATH
    if not path.exists():
        return f"No latency log yet ({path}). Talk to Jarvis first."
    groups = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        try:
            entry = json.loads(line)
            engine, steps = entry.get("tts") or "unknown", entry["steps"]
        except (ValueError, KeyError):
            continue
        for name in ("to_first_word", "first_speech", "wake_to_first_audio"):
            if name in steps:
                groups.setdefault(engine, {}).setdefault(name, []).append(steps[name])
    if not groups:
        return "Latency log is empty."
    rows = ["Median seconds per voice engine (n = requests measured)",
            f"{'voice':<10}{'step':<22}{'n':>4}{'median':>8}{'min':>8}{'max':>8}"]
    for engine in sorted(groups):
        for name, v in groups[engine].items():
            rows.append(f"{engine:<10}{name:<22}{len(v):>4}{statistics.median(v):>8.2f}{min(v):>8.2f}{max(v):>8.2f}")
    return "\n".join(rows)


if __name__ == "__main__":
    import sys
    print(compare() if "--compare" in sys.argv else summary())
