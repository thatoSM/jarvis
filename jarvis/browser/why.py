"""The "why" panel's record: what Jarvis saw, what he chose and why, step by step. In data\\why.jsonl on this PC only."""
import json
import threading
import time

from .. import config

KEEP_BYTES = 500_000
_local = threading.local()
_lock = threading.Lock()


def path():
    return config.DATA_DIR / "why.jsonl"


def set_task(task: str) -> None:
    _local.task = task


def reason(text: str) -> None:
    """The model's own "why" for the step it is about to take."""
    _local.reason = (text or "")[:200]


def step(saw: str, chose: str, result: str) -> None:
    line = {"time": time.strftime("%H:%M:%S"), "task": getattr(_local, "task", "")[:120], "saw": saw[:160], "chose": chose[:160],
            "why": getattr(_local, "reason", ""), "result": result[:160]}
    _local.reason = ""
    try:
        with _lock:
            path().parent.mkdir(parents=True, exist_ok=True)
            if path().exists() and path().stat().st_size > KEEP_BYTES:
                lines = path().read_text(encoding="utf-8").splitlines()
                path().write_text("\n".join(lines[len(lines) // 2:]) + "\n", encoding="utf-8")
            with open(path(), "a", encoding="utf-8") as f:
                f.write(json.dumps(line, ensure_ascii=False) + "\n")
        from .. import appdata  # late: appdata reads logs through modules that import this one
        appdata.use("why")
    except OSError:
        pass  # a log that cannot be written must never stop a job


def recent(n: int = 40) -> list:
    """Newest first."""
    try:
        lines = path().read_text(encoding="utf-8").splitlines()[-n:]
    except OSError:
        return []
    out = []
    for line in reversed(lines):
        try:
            out.append(json.loads(line))
        except ValueError:
            continue
    return out
