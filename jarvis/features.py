"""On/off switches for the optional features. Every one is OFF until you turn it on: "turn on chess coach" (or FEATURE_CHESS=1 in
.env). With all of them off this module answers nothing and Jarvis behaves as if the features did not exist."""
import importlib
import json
import os
import re

from . import config
from . import result as res

# name: (what you call it, spoken names, module with try_local(t, original) -> reply or None)
FEATURES = {
    "chess": ("Chess coach", r"chess coach(?:ing)?", "jarvis.chesscoach"),
    "app": ("The Jarvis app", r"(?:jarvis )?app", "jarvis.appcommands"),
    "control": ("PC control commands", r"(?:pc|system) controls?", "jarvis.control"),
    "usage": ("Usage and internet", r"usage(?: and internet| tracking)?", "jarvis.usage"),
    "rules": ("Fast rules and game mode", r"(?:fast )?rules(?: engine)?", "jarvis.rules"),
    "projects": ("Project check", r"project check", "jarvis.projects"),
    "typing": ("Voice typing", r"voice typing feature", "jarvis.voicetyping"),
    "routines": ("Routines", r"routines", "jarvis.routines"),
    "phone": ("Phone", r"phone(?: page| control)?", "jarvis.phone"),
}


def _file():
    return config.DATA_DIR / "features.json"


def _saved() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def on(name: str) -> bool:
    forced = os.getenv(f"FEATURE_{name.upper()}", "").strip().lower()
    if forced:
        return forced in ("1", "true", "on", "yes")
    return bool(_saved().get(name))


def set_on(name: str, value: bool) -> None:
    saved = _saved()
    saved[name] = bool(value)
    _file().parent.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(saved), encoding="utf-8")


def start_background():
    """Features that work in the background (only those switched on)."""
    for name, (_, _, module) in FEATURES.items():
        if on(name):
            start = getattr(importlib.import_module(module), "start", None)
            if start:
                start()


def _set(name, label, value):
    set_on(name, value)
    if on(name) != value:
        return res.failed(f"{label} is set in your .env file (FEATURE_{name.upper()}), so I cannot change it here.", "set in .env", "the setting")
    module = importlib.import_module(FEATURES[name][2])
    if value:
        start_background()
    elif shutdown := getattr(module, "shutdown", None):
        shutdown()
    note = getattr(module, "missing", lambda: "")() if value else ""
    line = f"{label} is {'on' if value else 'off'}."
    return res.ok(f"{line} {note}".strip(), "read the setting back", say=f"{line} {note}" if note else "")


def _switch_job(t: str):
    for name, (label, spoken, _) in FEATURES.items():
        m = re.fullmatch(rf"(?:turn|switch) (on|off) (?:the )?(?:{spoken})|(?:turn|switch) (?:the )?(?:{spoken}) (on|off)", t)
        if m:
            value = (m.group(1) or m.group(2)) == "on"
            return lambda name=name, label=label, value=value: _set(name, label, value)
    return None


def jobs(t: str, original: str = ""):
    """A switch command, or what a feature that is on would do with `t`: functions not yet called."""
    from . import voicetyping
    original = original or t
    if voicetyping._mode["on"] and on("typing"):  # while you dictate, your words are text, not commands
        if job := voicetyping.job(t, original):
            yield job
    if job := _switch_job(t):
        yield job
    for name, (_, _, module) in FEATURES.items():
        if on(name):
            if job := importlib.import_module(module).job(t, original):
                yield job


def try_local(t: str, original: str = ""):
    """The reply of a switch command or of a feature that is on, else None."""
    for job in jobs(t, original):
        reply = job()
        if reply is not None:
            return reply
    return None
