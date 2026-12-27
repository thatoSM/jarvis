"""What the app's HUD shows: your words, his answer and what he is doing, in data/hud.json.
The voice side only changes a few values and returns; its own small thread writes the file, so speaking is never held up.
The app is another program and only reads."""
import json
import os
import threading
import time

from . import config, look, news, status

KEEP_STEPS = 6
STALE = 180  # a step still "running" after this long is one whose program stopped
_data = {"heard": "", "answer": "", "steps": []}
_lock = threading.Lock()
_file_lock = threading.Lock()
_wake = threading.Event()
_writer = None
_answered = False


def path():
    return config.DATA_DIR / "hud.json"


def _changed():
    global _writer
    _wake.set()
    if _writer is None:
        _writer = threading.Thread(target=_write_loop, daemon=True, name="hud-feed")
        _writer.start()


def _write_loop():
    while True:
        _wake.wait()
        time.sleep(0.08)  # words arrive in bursts: one write for all of them
        flush()


def flush():
    _wake.clear()
    with _lock:
        text = json.dumps(_data, ensure_ascii=False)
    try:
        with _file_lock:  # WHY: two writers sharing one temporary file left the screen with nothing on it
            path().parent.mkdir(parents=True, exist_ok=True)
            tmp = path().with_name(f"hud.{os.getpid()}.tmp")
            tmp.write_text(text, encoding="utf-8")
            os.replace(tmp, path())
    except OSError:
        pass  # a screen that cannot be updated must never stop him


def heard(text):
    global _answered
    text = (text or "").strip()
    if not text:
        return
    with _lock:
        if _answered and text != _data["heard"]:
            _data.update(answer="", steps=[])
            _answered = False
        _data["heard"] = text[-600:]
    _changed()


def answer(text, add=False):
    global _answered
    text = (text or "").strip()
    with _lock:
        _data["answer"] = (f"{_data['answer']} {text}".strip() if add and _answered else text)[-4000:]
        _answered = bool(text) or (add and _answered)
    _changed()


def step_start(name, args=None):
    """A tool is running: this is what turns the core to "acting"."""
    detail = ", ".join(str(v)[:40] for v in (args or {}).values() if isinstance(v, (str, int)) and str(v))
    step = {"text": f"{name.replace('_', ' ')}: {detail}" if detail else name.replace("_", " "), "at": time.time(), "state": "running"}
    look.now.counts["steps"] += 1
    with _lock:
        _data["steps"] = (_data["steps"] + [step])[-KEEP_STEPS:]
    _changed()
    return step


def step_end(step, ok):
    """ok: True = confirmed done, False = failed, None = could not be confirmed (the HUD then celebrates nothing)."""
    if ok is not None:
        look.now.counts["ok" if ok else "fail"] += 1
    with _lock:
        step["state"] = "unsure" if ok is None else "done" if ok else "failed"
    _changed()


def running(now=None) -> bool:
    """A tool is at work right now (from memory: nothing is read from disk)."""
    now = time.time() if now is None else now
    with _lock:
        return any(s.get("state") == "running" and now - s.get("at", 0) < STALE for s in _data["steps"])


def read(now=None) -> dict:
    """For the app: the last words and steps, and the state to show."""
    try:
        found = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        found = {}
    now = time.time() if now is None else now
    steps = [s for s in found.get("steps", []) if isinstance(s, dict)]
    state = status.read() or "idle"
    if state != "waiting" and any(s.get("state") == "running" and now - s.get("at", 0) < STALE for s in steps):
        state = "acting"
    return {"state": state, "heard": found.get("heard", ""), "answer": found.get("answer", ""), "steps": steps,
            "news": news.latest()}


def delete():
    with _lock:
        _data.update(heard="", answer="", steps=[])
    path().unlink(missing_ok=True)


# ---------- the camera's "stop" (your open hand) ----------
def stop_file():
    return config.DATA_DIR / "camera-stop"


def watch_camera_stop(every=0.25):
    """The camera is its own program; this is how your open hand reaches the voice. One file check, four times a second."""
    def stamp():
        try:
            return stop_file().stat().st_mtime
        except OSError:
            return 0.0

    def run():
        from . import stopflag
        last = stamp()
        while True:
            time.sleep(every)
            seen = stamp()
            if seen > last:
                last = seen
                if status.busy():
                    stopflag.request_stop("you held up your hand")

    threading.Thread(target=run, daemon=True, name="camera-stop").start()
