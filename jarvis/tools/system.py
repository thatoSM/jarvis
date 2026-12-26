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
