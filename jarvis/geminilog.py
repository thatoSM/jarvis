"""One line per Gemini failure in data/gemini-failures.csv (time, where, why). Never raises: a log must not break a reply."""
import csv
import threading
import time

from . import config

_lock = threading.Lock()


def record(where: str, why: str) -> None:
    try:
        path = config.GEMINI_FAIL_LOG
        path.parent.mkdir(parents=True, exist_ok=True)
        with _lock:
            new = not path.exists()
            with open(path, "a", newline="", encoding="utf-8") as f:
                w = csv.writer(f)
                if new:
                    w.writerow(["time", "where", "why"])
                w.writerow([time.strftime("%Y-%m-%d %H:%M:%S"), where, why[:300]])
    except OSError:
        pass
