"""On/off switches for the features. Every finished one is ON until you turn it off (the phone page is the exception):
"turn off jarvis app", or FEATURE_APP=0 in .env. With all of them off this module answers nothing and Jarvis behaves as if the features did not exist."""
import difflib
import importlib
import json
import os
import re

from . import config
from . import result as res

OFF_BY_DEFAULT = ("phone", "camera")
# name: (what you call it, spoken names, module with try_local(t, original) -> reply or None)
FEATURES = {
    "app": ("The Jarvis app", r"(?:jarvis )?app", "jarvis.appcommands"),
    "control": ("PC control commands", r"(?:pc|system) controls?", "jarvis.control"),
    "usage": ("Usage and internet", r"usage(?: and internet| tracking)?", "jarvis.usage"),
    "rules": ("Fast rules", r"(?:fast )?rules(?: engine)?", "jarvis.rules"),
    "projects": ("Project check", r"project check", "jarvis.projects"),
    "typing": ("Voice typing", r"voice typing feature", "jarvis.voicetyping"),
    "routines": ("Routines", r"routines", "jarvis.routines"),
    "news": ("News watches", r"news watch(?:es|ing)?", "jarvis.news"),
    "camera": ("The camera", r"(?:web ?)?cam(?:era)?", "jarvis.camera"),
    "phone": ("Phone", r"phone(?: page| control)?", "jarvis.phone"),
    "agent": ("Browser agent", r"browser agent", "jarvis.browser.feature"),
}


# what each feature does, for the model (and jarvis_feature). Every entry of FEATURES needs one: a test checks it.
ABOUT = {
    "app": "your own window on this PC; open_app with Jarvis brings it to the front. It has a Camera button, an Earth button and pages for {pages}",
    "control": "Windows settings and system commands by voice",
    "usage": "counts Gemini and internet use",
    "rules": "instant commands",
    "projects": "checks the user's code projects",
    "typing": "types what the user dictates",
    "routines": "runs several steps from one phrase",
    "news": "watches free news sources for a topic",
    "camera": "the webcam: shown in the Jarvis app; camera_look takes one look, camera_watch keeps watching live",
    "phone": "a page to use you from a phone (only the user's own words \"turn on phone\" switch it on)",
    "agent": "uses a web browser for multi-step jobs",
}


def prompt() -> str:
    """What you can do, built from FEATURES so the model never denies something that exists."""
    from .appcommands import PAGES
    lines = [f"- {label} [{name}, {'on' if on(name) else 'off'}]: {ABOUT[name].format(pages=', '.join(dict.fromkeys(PAGES.values())))}"
             for name, (label, _, _) in FEATURES.items()]
    return ("\nYour features. Never say you cannot do one of these or that it does not exist: use your tools, and if it is off and the "
            "user asks for it, turn it on with jarvis_feature. To open the camera in your app: jarvis_feature camera, then open_app Jarvis.\n"
            + "\n".join(lines)
            + "\nYour app's System panel shows CPU, graphics card, memory, temperature and fan gauges, and 'Internet: down, up', which "
            "is the download and upload speed. Asked about anything on your own screen, read it with pc_read_screen first; never guess.")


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
    return bool(_saved().get(name, name not in OFF_BY_DEFAULT))


def chosen(name: str) -> bool:
    """Switched on by you (voice or .env), not just on by default."""
    return on(name) and (bool(os.getenv(f"FEATURE_{name.upper()}", "").strip()) or name in _saved())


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
    forced = os.getenv(f"FEATURE_{name.upper()}", "").strip().lower()
    if value and forced in ("", "1", "true", "on", "yes"):
        if turn_on := getattr(importlib.import_module(FEATURES[name][2]), "turn_on", None):
            return turn_on()  # it may be missing parts or blocked, so it decides what "on" means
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


# what a feature sounds like, for a name that was misheard ("phone pace")
_SOUNDS = {"app": ("jarvis app",), "control": ("pc control", "system control"),
           "usage": ("usage tracking",), "rules": ("fast rules", "rules engine"), "projects": ("project check",),
           "typing": ("voice typing", "voice typing feature"), "routines": ("routines",), "news": ("news watches",), "phone": ("phone control", "phone page"), "camera": ("camera",)}
_CLOSE, _MARGIN = 0.72, 0.08


def _sounds_like(t: str):
    """"turn on phone pace": when one feature is clearly closest, ask "Turn on the phone page?" and take a yes."""
    m = re.fullmatch(r"(?:turn|switch) (on|off) (?:the )?([a-z ]+)|(?:turn|switch) (?:the )?([a-z ]+?) (on|off)", t)
    if not m:
        return None
    word, spoken = m.group(1) or m.group(4), m.group(2) or m.group(3)
    scores = sorted(((max(difflib.SequenceMatcher(None, spoken, s).ratio() for s in sounds), name)
                     for name, sounds in _SOUNDS.items()), reverse=True)
    if scores[0][0] < _CLOSE or scores[0][0] - scores[1][0] < _MARGIN:
        return None
    name = scores[0][1]
    label, value, called = FEATURES[name][0], word == "on", _SOUNDS[name][0]

    def ask():
        from . import names
        names.ask([called], lambda _choice: _set(name, label, value))
        question = f"Turn {word} the {called}?"
        return res.asked(question, say=question)
    return ask


def jobs(t: str, original: str = ""):
    """A switch command, or what a feature that is on would do with `t`: functions not yet called."""
    from . import voicetyping
    original = original or t
    if voicetyping._mode["on"] and on("typing"):  # while you dictate, your words are text, not commands
        if job := voicetyping.job(t, original):
            yield job
    if job := _switch_job(t) or _sounds_like(t):
        yield job
    for name, (_, _, module) in FEATURES.items():
        if on(name):
            job_of = getattr(importlib.import_module(module), "job", None)  # some features have none: the model calls them as tools
            if job_of and (job := job_of(t, original)):
                yield job


def try_local(t: str, original: str = ""):
    """The reply of a switch command or of a feature that is on, else None."""
    for job in jobs(t, original):
        reply = job()
        if reply is not None:
            return reply
    return None
