"""Match a spoken app or site name against what really exists on this PC, and never guess.

resolve() answers one of: ("act", name), ("ask", [one or two names]) or ("unknown", []). When it is "ask", the choice is
remembered for PENDING_SECONDS and your next words ("Chrome", "the first one", "yes", "no") settle it."""
import difflib
import json
import subprocess
import sys
import threading
import time

from . import config, health
from .winproc import NO_WINDOW

SURE, CLOSE, MARGIN = 0.85, 0.7, 0.1
PENDING_SECONDS = 30.0
FULL_LIST = 20  # an app list at least this long is Windows' own list: a name that is not on it is really not there

_installed = None
_pending = None  # (choices, action, expires)


def key(name):
    return "".join(c for c in (name or "").lower() if c.isalnum())


_ids = {}  # app name (lower case) -> AppID, from Get-StartApps


def parse_start_apps(text):
    """Get-StartApps as JSON -> [(name, AppID)]. One app comes back as an object, not a list."""
    try:
        data = json.loads(text or "[]")
    except ValueError:
        return []
    data = [data] if isinstance(data, dict) else data
    return [(str(d["Name"]).strip(), str(d["AppID"]).strip()) for d in data if d.get("Name") and d.get("AppID")]


def app_id(name):
    installed()
    return _ids.get((name or "").strip().lower())


def _start_apps():
    """Every app in the Start Menu, Store apps included (Windows only; [] elsewhere or when it fails)."""
    if sys.platform != "win32":
        return []
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command",
                              "[Console]::OutputEncoding=[Text.Encoding]::UTF8; Get-StartApps | ConvertTo-Json -Compress"],
                             capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=20, creationflags=NO_WINDOW).stdout
    except (OSError, ValueError, subprocess.SubprocessError):
        return []
    apps = parse_start_apps(out)
    _ids.update({name.lower(): appid for name, appid in apps})
    return [name for name, _appid in apps]


def installed():
    global _installed
    if _installed is None:
        _installed = _start_apps()
    return _installed


def warm():
    """Read the app list in the background at start-up, so the first "open ..." is not slow."""
    threading.Thread(target=installed, daemon=True, name="app-list").start()


def _corrections_file():
    return config.DATA_DIR / "corrections.json"


def corrections():
    try:
        return json.loads(_corrections_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def save_correction(heard, meant):
    """Called only after you said yes. Used for app and site names only, so it can never change a risky command."""
    data = corrections()
    data[key(heard)] = meant
    health.write_json(_corrections_file(), data)


def resolve(spoken, candidates):
    wanted = key(spoken)
    learned = corrections().get(wanted)
    if learned:
        return "act", learned
    by_key = {}
    for c in candidates:
        by_key.setdefault(key(c), c)
    if wanted in by_key:
        return "act", by_key[wanted]  # said exactly: no question, even if a longer name also exists
    scored = sorted(((difflib.SequenceMatcher(None, wanted, k).ratio(), c) for k, c in by_key.items() if k), reverse=True)
    if not scored or scored[0][0] < CLOSE:
        # "visual studio" for "Visual Studio Code": the only name that starts with what you said
        starts = [c for c in by_key.values() if c.lower().startswith(spoken.lower().strip() + " ")]
        if len(starts) == 1:
            return "act", starts[0]
        return ("ask", starts[:2]) if starts else ("unknown", [])
    best, name = scored[0]
    second = scored[1] if len(scored) > 1 else (0.0, "")
    if second[0] >= CLOSE and best - second[0] <= MARGIN:
        return "ask", [name, second[1]]
    return ("act", name) if best >= SURE else ("ask", [name])


def ask(choices, action):
    """Remember the question and return the words to say."""
    global _pending
    _pending = (list(choices), action, time.monotonic() + PENDING_SECONDS)
    said = [c[0].upper() + c[1:] for c in choices]
    return f"{said[0]} or {said[1]}?" if len(said) > 1 else f"Did you mean {choices[0]}?"


def forget_question():
    global _pending
    _pending = None


def would_answer(text) -> bool:
    """True when `text` answers the open question. Changes nothing."""
    global _pending
    before = _pending
    if before is None:
        return False
    choices, _action, expires = before
    try:
        return answer_with(text, choices, lambda _choice: True, expires) is not None
    finally:
        _pending = before


def answer(text):
    """The reply when `text` answers the open question, else None (the question is then dropped)."""
    global _pending
    if _pending is None:
        return None
    choices, action, expires = _pending
    _pending = None
    return answer_with(text, choices, action, expires)


def answer_with(text, choices, action, expires):
    if time.monotonic() > expires:
        return None
    words = [w for w in "".join(c if c.isalnum() else " " for c in text.lower()).split() if w not in ("the", "please", "one", "i", "said", "meant")]
    said = "".join(words)
    if said in ("no", "nope", "neither", "cancel", "nevermind"):
        return "Okay, I will leave it."
    if len(choices) == 1 and said in ("yes", "yeah", "yep", "yesplease", "correct"):
        return action(choices[0])
    if len(choices) > 1 and said in ("first", "second"):
        return action(choices[0 if said == "first" else 1])
    for c in choices:
        if said == key(c) or said == "no" + key(c):
            return action(c)
    return None
