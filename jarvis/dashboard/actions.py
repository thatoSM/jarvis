"""The ONLY things Jarvis can change on your PC from the dashboard. Each action is a whitelisted entry in ACTIONS.
The model picks an action name and a target; it never supplies a command. A target must be something the scan
discovered (an app that is running, a startup item that exists, a folder that is a project...). The yes/no question
is built here from facts, and confirm.py asks it before `run` is called."""
import re
import threading
import time
from pathlib import Path

from . import host as hostmod
from .. import config, result as res, windowcmd, winfocus
from .scanner import CACHE, FRESH_SECONDS

MB = 1024 ** 2


def _snapshot():
    """The last scan, however old: a new one took 11 s on the PC, and "close Notepad" waited for it. It is renewed behind your back."""
    snap = CACHE.snapshot
    if snap is None:
        return CACHE.get()
    if CACHE.clock() - snap.get("taken_at", 0) > FRESH_SECONDS:
        threading.Thread(target=CACHE.get, daemon=True).start()
    return snap


# ---- each action: check(host, target) -> problem text or None;  ask(host, target) -> question;  run(host, target) -> result ----

def _running_app(snap, target):
    for p in snap["data"].get("memory", {}).get("top", []):
        if p["name"].lower() == target.strip().lower() or p["name"].lower() == target.strip().lower() + ".exe":
            return p
    return None


def check_close(host, target):
    p = _running_app(_snapshot(), target)
    if not p:
        return f"'{target}' is not one of the biggest programs I found running, so I will not close it. Ask for the memory details first."
    if p["name"].lower() in hostmod.PROTECTED_PROGRAMS:
        return f"{p['name']} is a protected program. I never close that."
    if not p["mine"]:
        return f"{p['name']} is not running under your account, so I will not touch it."
    return None


def _own_app(target) -> bool:
    """"Jarvis", "Jarvis.exe", "the Jarvis app": his own window. Closing it never stops him."""
    from .. import appwindow
    return appwindow.is_mine(re.sub(r"(?i)\.exe$", "", (target or "").strip()))


def _app_windows() -> list:
    from .. import identity, winfocus
    return [handle for handle, title in winfocus.windows() if title == identity.name()]  # exactly: not a console that mentions him


def _windows(host, name):
    """The windows that "close X" means: the program's own, else (for "XServices" and the like) the window called X."""
    if _own_app(name):
        return _app_windows()
    handles = host.windows_of(name)
    if handles:
        return handles
    stem = re.sub(r"(?i)(\.exe|services?|helper|background)+$", "", name).rstrip(" _-")
    words = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stem).lower()  # "RiotClient" is the window "Riot Client"
    window = windowcmd.find(words) if len(words) > 2 else None
    return [window[0]] if window else []


def _named(target):
    """The program "close X" means: one of the big ones by its own name, else whatever you called it."""
    if _own_app(target):
        return target.strip()
    app = _running_app(_snapshot(), target)
    return app["name"] if app else target.strip()


def check_close_window(host, target):
    if _own_app(target):
        return None if _app_windows() else "The app window is not open. I keep running in the background."
    # WHY not only the big programs: "close Duolingo" closes its window, as the X button does, however small it is
    if _running_app(_snapshot(), target) and (why := check_close(host, target)):
        return why
    name = _named(target)
    if {name.lower(), name.lower() + ".exe"} & set(hostmod.PROTECTED_PROGRAMS):
        return f"{name} is a protected program. I never close that."
    if not _windows(host, name):
        return f"{name} has no window: it is a background process. I only stop one of those if you ask me to stop it."
    return None


def ask_close(host, target):
    return f"Close {_named(target).removesuffix('.exe')}?"


def run_close(host, target):
    """Only asks the windows to close, as their X button does: the program can still ask about unsaved work."""
    name = _named(target)
    if why := windowcmd._blocked():
        return res.failed(why, "not_now", say=why)
    asked = _windows(host, name)
    shut = [windowcmd.shut(handle) for handle in asked]
    threading.Thread(target=CACHE.get, kwargs={"refresh": True}, daemon=True).start()  # a full scan took 11 s: nobody waits for it
    name = name.removesuffix(".exe")
    if _own_app(name):
        name = "the app window. I am still here"
    # WHY look again: "closed" means no window of it is there now, not only the ones asked to close
    if shut and all(shut) and not set(host.windows_of(_named(target))) - set(asked):
        return res.ok(f"Closed {name}.", "the window is gone", say=f"Closed {name}.")
    line = f"I asked {name} to close, but it is still open. It may be asking you to save."
    return res.unconfirmed(line, "still open", say=line)


def ask_stop(host, target):
    p = _running_app(_snapshot(), target)
    return f"Stop {p['name'].removesuffix('.exe')} completely and lose any unsaved work?"


def run_stop(host, target):
    p = _running_app(_snapshot(), target)
    n = host.terminate_named(p["name"])
    CACHE.get(refresh=True)
    return res.unconfirmed(f"Asked {n} {p['name']} process(es) to close.", "not_checked", say=f"I asked {p['name']} to close, but I have not checked that it did.")


def check_unload(host, target):
    loaded = _snapshot()["data"].get("tools", {}).get("ollama", {}).get("loaded", [])
    return None if loaded else "No Ollama model is loaded in memory right now."


def ask_unload(host, target):
    loaded = _snapshot()["data"]["tools"]["ollama"]["loaded"]
    return "Unload " + ", ".join(f"{m['name']} ({m['vram_mb']} MB video memory)" for m in loaded) + " from memory? Ollama will load it again on the next question."


def run_unload(host, target):
    from .. import config
    done = []
    for m in _snapshot()["data"]["tools"]["ollama"]["loaded"]:
        if host.http_json(config.OLLAMA_URL.rstrip("/") + "/api/generate", data={"model": m["name"], "keep_alive": 0}, timeout=10) is not None:
            done.append(m["name"])
    CACHE.get(refresh=True)
    if done:
        return res.ok("Unloaded " + ", ".join(done) + ".", "Ollama accepted it")
    return res.failed("Ollama did not accept the request.", "not_accepted")


def _temp_files(host, target):
    try:
        days = max(1, min(365, int(target or 7)))
    except ValueError:
        days = 7
    return days, host.old_files(host.temp_dir(), days)


def check_temp(host, target):
    _, files = _temp_files(host, target)
    return None if files else "There are no old temporary files to delete."


def ask_temp(host, target):
    days, files = _temp_files(host, target)
    return f"Delete {len(files)} files ({sum(s for _, s in files) / MB:.0f} megabytes) from your temp folder that are older than {days} days? Files in use are skipped."


def run_temp(host, target):
    days, files = _temp_files(host, target)
    root = host.temp_dir().resolve()
    freed = deleted = 0
    for path, size in files:
        try:
            Path(path).resolve().relative_to(root)  # never delete anything outside the temp folder
        except ValueError:
            continue
        if host.delete_file(path):
            deleted += 1
            freed += size
    CACHE.get(refresh=True)
    return res.ok(f"Deleted {deleted} old temp files and freed about {freed / MB:.0f} megabytes.", "each deleted file was counted")


def _startup_item(target, want_enabled):
    for e in _snapshot()["data"].get("startup", {}).get("items", []):
        if e["name"].lower() == target.strip().lower():
            return e
    return None


def _check_startup(host, target, enabled):
    e = _startup_item(target, enabled)
    if not e:
        return f"I did not find a startup item called '{target}'. Ask for the startup details first."
    if e["scope"] != "user":
        return f"{e['name']} starts for all users, which needs administrator rights. Switch it off in Task Manager > Startup apps."
    if e["enabled"] == enabled:
        return f"{e['name']} is already {'on' if enabled else 'off'}."
    return None


def _run_startup(host, target, enabled):
    e = _startup_item(target, enabled)
    host.set_startup_enabled(e, enabled)
    CACHE.get(refresh=True)
    return res.ok(f"{e['name']} will {'now' if enabled else 'no longer'} start with Windows. You can undo this in Task Manager > Startup apps.", "the startup entry was written")


def check_folder(host, target):
    return None if _folder_for(target) else f"I do not know a project or drive called '{target}'."


def _folder_for(target):
    data, t = _snapshot()["data"], target.strip().lower()
    mine = re.sub(r"^(?:my|the) | folder$", "", t)
    if mine in KNOWN_FOLDERS and (Path.home() / mine.title()).is_dir():
        return str(Path.home() / mine.title())
    for r in data.get("repos", {}).get("items", []):
        if r["name"].lower() == t:
            return r["path"]
    for d in data.get("disks", {}).get("items", []):
        if d["mount"].rstrip("\\/").lower() == t.rstrip("\\/:") + ":" or d["mount"].lower().rstrip("\\/") == t.rstrip("\\/"):
            return d["mount"]
    return None


KNOWN_FOLDERS = ("downloads", "documents", "pictures", "desktop", "music", "videos")


def run_folder(host, target):
    path = _folder_for(target)
    host.open_folder(path)
    if _shows(host, Path(path).name or path):
        return res.ok(f"Opened {target} in the file explorer.", "a window with its name is there" if host.windows else "Windows took the command")
    line = f"I asked for {target} to be opened, but no window with that name has appeared."
    return res.unconfirmed(line, "not_seen", say=line)


def _shows(host, name: str) -> bool:
    """A window whose title holds the folder's name, within a few seconds. True where titles cannot be read."""
    if not host.windows or config.UNDER_TEST:
        return True
    end = time.monotonic() + 5.0
    while time.monotonic() < end:
        if any(name.lower().rstrip("\\:") in title.lower() for _handle, title in winfocus.windows()):
            return True
        time.sleep(0.2)
    return False


ACTIONS = {
    "close_program": {"check": check_close_window, "ask": ask_close, "run": run_close, "target": "name of a big running program, e.g. chrome.exe"},
    "stop_program": {"check": check_close, "ask": ask_stop, "run": run_stop, "target": "as close_program; ends its processes"},
    "unload_ollama_models": {"check": check_unload, "ask": ask_unload, "run": run_unload, "target": "(none)"},
    "clean_temp_files": {"check": check_temp, "ask": ask_temp, "run": run_temp, "target": "age in days, default 7"},
    "disable_startup_item": {"check": lambda h, t: _check_startup(h, t, False), "ask": lambda h, t: f"Stop {t} from starting with Windows? It stays installed, and you can turn it back on.",
                             "run": lambda h, t: _run_startup(h, t, False), "target": "name of one of your startup items"},
    "enable_startup_item": {"check": lambda h, t: _check_startup(h, t, True), "ask": lambda h, t: f"Let {t} start with Windows again?",
                            "run": lambda h, t: _run_startup(h, t, True), "target": "name of one of your startup items"},
    "open_folder": {"check": check_folder, "ask": lambda h, t: f"Open {t} in the file explorer?", "run": run_folder, "target": "Downloads, Documents, Pictures, Desktop, Music, Videos, a project name or a drive letter"},
}
