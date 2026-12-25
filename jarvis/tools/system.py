"""System dashboard tools. Two read-only tools and ONE action tool that only accepts names from a fixed list
(jarvis/dashboard/actions.py). The action tool always asks yes/no first, through the same @destructive guard as open_app."""
from .. import intent
from .. import result as res
from ..confirm import destructive
from ..dashboard import CACHE, actions, checks, host as hostmod

HOST = hostmod.Host()  # tests replace this with a fake PC


def system_check(refresh: bool = False) -> str:
    """Quick health check of this PC: disks, memory, graphics card heat, internet, Ollama, git projects. Use it ONLY when the
    user asks how the computer is doing, or for a system check / system status.

    Args:
        refresh: True to scan again now, False to reuse a scan from the last 5 minutes.
    """
    if not intent.asked_about_pc():
        return res.refused(intent.NOT_ASKED, "not_asked")
    return _report(checks.spoken_summary(CACHE.get(refresh=bool(refresh))))


def system_details(topic: str, filter: str = "") -> str:
    """Details about this PC found by scanning it. Topics: health, apps, services, startup, disks, memory, gpu,
    temperatures, network, tools (Python, Ollama, WSL, git), repos (the user's git projects).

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
    return actions.ACTIONS[action.strip().lower()]["ask"](HOST, target)


@destructive(_question, precheck=_precheck)
def system_action(action: str, target: str = "") -> str:
    """Change something on this PC after the user confirms. Actions: close_program (closes the windows of a big running program such as
    chrome.exe; background services keep running), stop_program (ends its processes: ONLY when the user asks to stop, kill or end
    the service or process, never for "close"), unload_ollama_models (frees video memory), clean_temp_files (target: age in days, default 7),
    disable_startup_item or enable_startup_item (target: name of a startup item), open_folder (target: a project name or
    a drive letter). Look the target up with system_details first. Never ask the user to confirm yourself.

    Args:
        action: One of close_program, stop_program, unload_ollama_models, clean_temp_files, disable_startup_item, enable_startup_item, open_folder.
        target: What the action applies to (see the list above); empty when none is needed.
    """
    return actions.ACTIONS[action.strip().lower()]["run"](HOST, target)
