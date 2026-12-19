"""Run all probes (in parallel, each with its own try/except) and keep the result as one snapshot dict.
A snapshot always says when it was taken, so every answer can say how old it is."""
import json
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from . import probes
from .host import Host

SNAPSHOT_FILE = Path(__file__).resolve().parent.parent.parent / "data" / "dashboard.json"
FRESH_SECONDS = 300  # a scan younger than this is reused instead of repeated


def scan(host=None, roots=None, ollama_url="http://localhost:11434", ollama_model="", jarvis_root=None, only=None):
    host = host or Host()
    jarvis_root = jarvis_root or Path(__file__).resolve().parent.parent.parent
    roots = probes.default_repo_roots(jarvis_root) if roots is None else roots
    jobs = {
        "apps": lambda: probes.apps(host), "services": lambda: probes.services(host), "startup": lambda: probes.startup(host),
        "disks": lambda: probes.disks(host), "memory": lambda: probes.memory(host), "gpu": lambda: probes.gpu(host),
        "temperatures": lambda: probes.temperatures(host), "network": lambda: probes.network(host),
        "tools": lambda: probes.tools(host, ollama_url, ollama_model), "repos": lambda: probes.repos(host, roots),
    }
    if only:
        jobs = {k: v for k, v in jobs.items() if k in only}
    started = time.time()
    results, errors = {}, {}

    def run(name, job):
        try:
            results[name] = job()
        except Exception as err:  # one broken probe must never hide the rest
            errors[name] = f"{type(err).__name__}: {err}"

    with ThreadPoolExecutor(max_workers=6) as pool:
        for name, job in jobs.items():
            pool.submit(run, name, job)
    return {"taken_at": host.now(), "seconds": round(time.time() - started, 1), "data": results, "errors": errors,
            "platform": "windows" if host.windows else "other"}


def age_text(snapshot, now=None):
    seconds = max(0, int((now or time.time()) - snapshot["taken_at"]))
    if seconds < 90:
        return "just now"
    return f"{seconds // 60} minutes ago"


def save(snapshot, path=None):
    path = Path(path or SNAPSHOT_FILE)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snapshot), encoding="utf-8")


def load(path=None):
    try:
        return json.loads(Path(path or SNAPSHOT_FILE).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


class Cache:
    """The latest snapshot in memory, shared by the startup summary and the tools. `get()` rescans only when it is old."""

    def __init__(self, scan_fn=scan, clock=time.time, persist=True):
        self.scan_fn, self.clock, self.persist = scan_fn, clock, persist
        self.snapshot = None
        self._lock = threading.Lock()

    def get(self, refresh=False):
        with self._lock:
            old = self.snapshot is None or refresh or self.clock() - self.snapshot["taken_at"] > FRESH_SECONDS
            if old:
                self.snapshot = self.scan_fn()
                if self.persist:
                    try:
                        save(self.snapshot)
                    except OSError:
                        pass
            return self.snapshot


CACHE = Cache()  # used by the tools and by main()
