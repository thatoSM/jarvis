"""System dashboard tools. Two read-only tools and ONE action tool that only accepts names from a fixed list
(jarvis/dashboard/actions.py). The action tool always asks yes/no first, through the same @destructive guard as open_app."""
import time

from .. import intent
from .. import result as res
from .. import keep, myrules, savecheck, winfocus
from ..confirm import destructive
from ..dashboard import CACHE, actions, checks, host as hostmod

HOST = hostmod.Host()  # tests replace this with a fake PC


def system_check(refresh: bool = False) -> str:
    """Quick health check of this PC. Use it ONLY when the user asks how the computer is doing, or for a system check.

    Args:
        refresh: True to scan again now, False to reuse one of the last 5 minutes.
    """
    if not intent.asked_about_pc():
        return res.refused(intent.NOT_ASKED, "not_asked")
    return _report(checks.spoken_summary(CACHE.get(refresh=bool(refresh))))


def system_details(topic: str, filter: str = "") -> str:
    """Details about this PC found by scanning it (tools = Python, Ollama, WSL, git; repos = the user's git projects).

    Args:
        topic: One of health, apps, services, startup, disks, memory, gpu, temperatures, network, tools, repos.
        filter: Optional word that the name must contain, e.g. 'chrome' for apps.
    """
    if not intent.asked_about_pc():
        return res.refused(intent.NOT_ASKED, "not_asked")
    return _report(checks.details(CACHE.get(), topic, filter))


def _report(text):
    return res.ok(text if intent.about_pc() else intent.QUIET_NOTE + text, "scanned this PC", say=text)


def _precheck(action: str, target: str = ""):
    spec = actions.ACTIONS.get(action.strip().lower())
    if spec is None:
        return res.refused("I can only do these: " + ", ".join(f"{name} (target: {s['target']})" for name, s in actions.ACTIONS.items()) + ".", "unknown_action")
    return spec["check"](HOST, target)


def _question(action: str, target: str = ""):
    question = actions.ACTIONS[action.strip().lower()]["ask"](HOST, target)
    if action.strip().lower() == "close_program" and (why := _unsaved.get(target)):
        kept = "its text is not saved" if why == savecheck.WHY else why[0].lower() + why[1:].rstrip(".")
        question = f"{question.rstrip('?')}, although {kept}?"
    return question


_unsaved = {}  # target -> why closing it could lose work, as just looked up
_saved, _stopped = {}, {}  # target -> what was saved before closing, or why it is not closed
_copied = {}  # target -> the windows whose whole text is proven to be in a copy on disk


def _needs_question(action: str, target: str = "") -> bool:
    """Closing a program asks only when work could be lost; its own "save?" box stays as well."""
    if action.strip().lower() == "open_folder":
        return False  # looking in a folder changes nothing
    if action.strip().lower() != "close_program":
        return True
    for notes in (_unsaved, _saved, _stopped, _copied):
        notes.pop(target, None)
    titles = dict(winfocus.windows())
    handles = actions._windows(HOST, actions._named(target))
    seen = [h for h in handles if titles.get(h)]
    if handles and not seen:
        return True  # nothing about it can be read
    for handle in seen:
        if why := myrules.unsaved_window(handle, titles[handle]):
            verdict, line = keep.before_close(handle, titles[handle], why)
            if verdict == "ask":
                _unsaved[target] = line
                return True
            if verdict == "stop":
                _stopped[target] = line
                return False
            _saved[target] = f"{_saved.get(target, '')} {line}".strip()
            _copied.setdefault(target, []).append(handle)
    return False


@destructive(_question, precheck=_precheck, ask_if=_needs_question)
def system_action(action: str, target: str = "") -> str:
    """Change something on this PC; it asks the user yes/no itself. close_program closes a program's windows (its services keep
    running). stop_program ends its processes: ONLY when the user says stop, kill or end the service or process, never for "close".
    unload_ollama_models frees video memory. Look the target up with system_details first.

    Args:
        action: close_program, stop_program, unload_ollama_models, clean_temp_files, disable_startup_item, enable_startup_item or open_folder.
        target: The program (chrome.exe), startup item, project name or drive letter. For clean_temp_files the age in days (default 7).
    """
    if line := _stopped.pop(target, ""):
        return res.failed(line, "not_saved", say=line)
    done = actions.ACTIONS[action.strip().lower()]["run"](HOST, target)
    if saved := _saved.pop(target, ""):
        done = res.of(done)
        if done.reason == "still open":  # Notepad asks about the original: the words are already in the copy
            from . import pc
            for handle in _copied.pop(target, ()):
                if winfocus.exists(handle):
                    pc.dont_save(handle)
            until = time.monotonic() + 2.0  # the window goes a moment after its box does
            while any(winfocus.exists(h) for h in actions._windows(HOST, actions._named(target))) and time.monotonic() < until:
                time.sleep(0.1)
            if not any(winfocus.exists(h) for h in actions._windows(HOST, actions._named(target))):
                done = res.ok("Closed it.", "the window is gone", say="Closed it.")
        return res.Result(f"{saved} {done}", done.status, done.reason, done.checked, f"{saved} {done._say or done}")
    return done


def pc_setting(setting: str, value: str = "") -> str:
    """Change or read one setting of this PC directly, without clicking. It reads the setting back and can be undone. Settings: 'volume' (0-100),
    'volume of spotify' (0-100), 'mute' (on/off), 'brightness' (0-100), 'dark mode' (on/off), 'power plan' (part of its name), 'refresh rate',
    'resolution' ('1920 by 1080'), 'wifi' and 'bluetooth' (on/off), 'network' (a saved one), 'screens' (extend, clone, external, internal),
    'fans' (the name of a configuration saved in FanControl; leave value empty to hear their names), 'action speed' (how fast you click and
    type: slow, normal, fast). Any other name opens that page of Windows Settings for you to finish with pc_use.

    Args:
        setting: Which setting, as in the list above.
        value: What it should become. Leave empty to only read it.
    """
    from .. import control
    try:
        return control.setting(setting, value)
    except Exception as err:
        return res.failed(f"Windows would not do that, and I cannot say it happened: {str(err)[:100]}", "error", say="Windows would not do that.")


def internet_speed() -> str:
    """Measure the internet download speed now (a speed test, 10 to 45 seconds, no window opens) and return the number. Use web_search for anything else about the internet provider."""
    from .. import usage
    return usage.speed_test()


internet_speed.give_up_seconds = 75
