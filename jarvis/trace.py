"""One line per request in data/traces.jsonl: the words heard, each tool with its status and what was checked, and what was said.
It stays on this PC. REQUEST_TRACE=0 switches it off; "delete my logs" removes it."""
import json
import threading
import time

from . import checkpoint, config, request

MAX_BYTES = 2_000_000
_lock = threading.Lock()


def files():
    path = config.TRACE_FILE
    return [path, path.with_name(path.stem + "-old" + path.suffix)]


def line(req, heard: str, said: str, path: str) -> dict:
    results = req.results if req is not None else []
    return {"time": time.strftime("%Y-%m-%d %H:%M:%S"), "path": path, "heard": heard,
            "tools": [{"tool": name, "status": r.status, "reason": r.reason, "checked": r.checked} for name, r in results],
            "said": said, "ending": checkpoint.ending(req, said)}


def write(req, heard: str, said: str, path: str):
    """Never raises: a trace that cannot be written must not stop a request."""
    if not config.REQUEST_TRACE:
        return None
    try:
        entry = line(req, heard, said, path)
        now, old = files()
        with _lock:
            now.parent.mkdir(parents=True, exist_ok=True)
            if now.exists() and now.stat().st_size > MAX_BYTES:
                now.replace(old)
            with open(now, "a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
        return entry
    except Exception as err:
        print(f"(could not write the request trace: {err})")
        return None


def finish(req, path: str):
    """A Live request is over: written once, with everything that was said for it."""
    if req is None or req.traced:
        return None
    req.traced = True
    from . import muscle
    muscle.learn(req)  # a multi-step job that worked is remembered
    return write(req, req.words, " ".join(req.spoken), path)
