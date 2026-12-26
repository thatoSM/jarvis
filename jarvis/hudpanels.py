r"""What the app's panels and reactor need besides the words and steps in hud.py: research progress, timers, quiet time,
news hits, whether to stand still for a game, and how loud you and he are.

The loudness goes through a tiny memory-mapped file (data\hud-levels.bin): the voice program writes two numbers into
memory 30 times a second from its own thread, with no disk call in the voice's way, and the app reads them."""
import json
import mmap
import os
import struct
import threading
import time
import urllib.parse

from . import appdata, config, gamemode, gpumanager

_RECORD = struct.Struct("<dff")  # when, you, him
_reader = None
_publisher = None


def levels_file():
    return config.DATA_DIR / "hud-levels.bin"


def _open():
    path = levels_file()
    path.parent.mkdir(parents=True, exist_ok=True)
    with open(path, "a+b") as f:
        if os.fstat(f.fileno()).st_size < _RECORD.size:
            f.truncate(_RECORD.size)
        return mmap.mmap(f.fileno(), _RECORD.size)


def write_levels(memory, mic, voice):
    _RECORD.pack_into(memory, 0, time.time(), mic, voice)


def publish_levels():
    """Started once by the voice program. Never raises into it."""
    global _publisher
    if _publisher is not None or config.UNDER_TEST:
        return

    def run():
        from . import look, status
        try:
            memory = _open()
            while True:
                write_levels(memory, look.now.mic_level(), look.now.voice_level())
                time.sleep(1 / 30 if status.busy() else 0.25)
        except Exception as err:
            print(f"(the app's voice meter stopped: {err})")

    _publisher = threading.Thread(target=run, daemon=True, name="hud-levels")
    _publisher.start()


def levels(now=None) -> dict:
    """{"mic": 0-1, "voice": 0-1}; zeros when the voice program is not running."""
    global _reader
    try:
        if _reader is None:
            if not levels_file().exists():
                return {"mic": 0.0, "voice": 0.0}
            _reader = _open()
        at, mic, voice = _RECORD.unpack_from(_reader, 0)
    except (OSError, ValueError):
        return {"mic": 0.0, "voice": 0.0}
    if (time.time() if now is None else now) - at > 0.6:
        return {"mic": 0.0, "voice": 0.0}
    return {"mic": round(mic, 3), "voice": round(voice, 3)}


# ---------- research ----------
def _research_file():
    return config.DATA_DIR / "hud-research.json"


def publish_research(job):
    """Called by the job's own thread at each stage. A screen that cannot be updated never stops the job."""
    sources = [{"title": str(title)[:120], "site": (urllib.parse.urlsplit(url).hostname or "").removeprefix("www.")}
               for title, url, _ in list(job.sources)]
    value = {"topic": job.topic[:200], "step": job.step, "status": job.status, "sources": sources, "at": time.time()}
    try:
        config.DATA_DIR.mkdir(parents=True, exist_ok=True)
        tmp = _research_file().with_suffix(f".{threading.get_ident()}.tmp")
        tmp.write_text(json.dumps(value, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, _research_file())
    except OSError:
        pass


def research(now=None):
    value = _json(_research_file())
    if not isinstance(value, dict):
        return None
    age = (time.time() if now is None else now) - value.get("at", 0)
    # a finished job is shown for a short while; a "running" one that has not moved for 15 minutes was cut off
    return value if age < (20 if value.get("status") not in ("waiting", "running") else 900) else None


def _json(path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


# ---------- timers, quiet time, news ----------
def reminders(now=None) -> list:
    """The timers and reminders that are still to come, soonest first (the file jarvis/tools/timers.py keeps)."""
    now = time.time() if now is None else now
    found = _json(config.DATA_DIR / "timers.json")
    rows = [{"label": str(e.get("label", ""))[:60], "ends": float(e["ends"]), "at": bool(e.get("at"))}
            for e in (found if isinstance(found, list) else []) if isinstance(e, dict) and isinstance(e.get("ends"), (int, float))]
    return sorted((r for r in rows if r["ends"] > now), key=lambda r: r["ends"])[:6]


_quiet = (float("-inf"), "")


def quiet() -> str:
    """Why he is silent, or "". Asked at most every 5 seconds: finding a call means reading the registry."""
    global _quiet
    if time.monotonic() - _quiet[0] < 5:
        return _quiet[1]
    try:
        from . import quiet as rules  # quiet hours and do not disturb; absent in a copy without them
        why = rules.reason() or ""
    except Exception:
        why = ""
    _quiet = (time.monotonic(), why)
    return why


def news() -> list:
    try:
        from . import news as watches  # news watches; absent in a copy without them
        return watches.latest()
    except Exception:
        return []


def paused() -> bool:
    """A game is running: the app stops drawing and leaves the graphics card to it."""
    try:
        return bool(gamemode.active() or gpumanager.game_running())
    except Exception:
        return False


def extras() -> dict:
    return {"research": research(), "reminders": reminders(), "quiet": quiet(), "news": news(), "paused": paused(),
            "calm": appdata.state()["calm"]}
