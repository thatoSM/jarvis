"""Your Android phone, through Android's own USB or wireless debugging (adb), which you set up and can switch off.
Only the fixed commands below are ever sent. Messages, photos and notifications are never read; nothing is installed,
deleted, unlocked or changed in security settings. (PHONE.md has the steps.)"""
import re
import shutil
import subprocess

from . import result as res
from .winproc import NO_WINDOW

READ = {"battery": "dumpsys battery", "storage": "df /data", "memory": "cat /proc/meminfo", "android": "getprop ro.build.version.release",
        "patch": "getprop ro.build.version.security_patch"}
APPS = {"youtube": "com.google.android.youtube", "chrome": "com.android.chrome", "whatsapp": "com.whatsapp", "maps": "com.google.android.apps.maps",
        "spotify": "com.spotify.music", "clock": "com.google.android.deskclock", "settings": "com.android.settings"}


def _say(maker, text, *more):
    return maker(text, *more, say=text)


def adb(command: str, run=subprocess.run):
    """The output of `adb shell <command>`, or None. Only commands this module builds reach it."""
    path = shutil.which("adb")
    if path is None and run is subprocess.run:
        return None
    try:
        done = run([path or "adb", "shell", command], capture_output=True, text=True, errors="replace", timeout=10, creationflags=NO_WINDOW)
    except (OSError, subprocess.SubprocessError):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def info(shell=adb) -> list:
    """[[name, value]]. A value the phone will not give says so."""
    raw = {key: shell(command) for key, command in READ.items()}
    out = []
    level = re.search(r"level: (\d+)", raw["battery"] or "")
    out.append(["Battery", f"{level.group(1)}%" if level else "not available"])
    disk = re.findall(r"\s(\d+)\s+(\d+)\s+(\d+)\s+\d+%", raw["storage"] or "")
    out.append(["Storage free", f"{int(disk[-1][2]) / 1024 ** 2:.0f} of {int(disk[-1][0]) / 1024 ** 2:.0f} GB" if disk else "not available"])
    total, free = (re.search(rf"{k}:\s+(\d+)", raw["memory"] or "") for k in ("MemTotal", "MemAvailable"))
    out.append(["Memory free", f"{int(free.group(1)) / 1024 ** 2:.1f} of {int(total.group(1)) / 1024 ** 2:.1f} GB" if total and free else "not available"])
    out.append(["Android", raw["android"] or "not available"])
    out.append(["Security update", raw["patch"] or "not available"])
    return out


def status(shell=adb):
    rows = info(shell)
    if all(v == "not available" for _, v in rows):
        return _say(res.failed, "I cannot reach your phone. PHONE.md has the steps to set up debugging.", "adb did not answer", "nothing")
    return _say(res.ok, "Phone: " + ", ".join(f"{n.lower()} {v}" for n, v in rows) + ".", "read from the phone")


def control(command, done_text, shell=adb):
    if shell(command) is None:
        return _say(res.failed, "Your phone did not accept that.", "refused by the phone", "nothing")
    return _say(res.unconfirmed, done_text, "sent, not read back", "nothing")


def volume(percent, shell=adb):
    top = shell("cmd media_session volume --stream 3 --get")
    limit = re.search(r"range \[0\.\.(\d+)\]", top or "")
    if not limit:
        return _say(res.failed, "Your phone would not tell me its volume, so I changed nothing.", "cannot be read", "volume")
    steps = round(int(limit.group(1)) * max(0, min(100, percent)) / 100)
    shell(f"cmd media_session volume --stream 3 --set {steps}")
    now = re.search(r"volume is (\d+)", shell("cmd media_session volume --stream 3 --get") or "")
    if now and int(now.group(1)) == steps:
        return _say(res.ok, f"Phone volume {percent} percent.", "read it back")
    return _say(res.failed, "The phone's volume did not change.", "read-back does not match", "volume")


def send_text(text, shell=adb):
    safe = re.sub(r"[^A-Za-z0-9 .,?!@_-]", "", text)[:500]  # nothing the phone's shell could read as a command
    if not safe:
        return _say(res.failed, "There was nothing I can safely send.", "empty", "nothing")
    return control("input text '" + safe.replace(" ", "%s") + "'", "Typed it on the phone.", shell)


def job(t: str, original: str = ""):
    if re.fullmatch(r"(?:(?:my )?phone (?:status|battery)|how is my phone|check my phone)", t):
        return lambda: status()
    m = re.fullmatch(r"(?:set )?(?:my )?phone volume (?:to )?(\d{1,3})(?: ?percent)?", t)
    if m:
        return lambda: volume(int(m.group(1)))
    m = re.fullmatch(r"(?:set )?(?:my )?phone brightness (?:to )?(\d{1,3})(?: ?percent)?", t)
    if m:
        return lambda: control(f"settings put system screen_brightness {round(255 * min(100, int(m.group(1))) / 100)}", "Sent the brightness.")
    m = re.fullmatch(r"(?:turn )?(?:my )?phone do not disturb (on|off)|turn (on|off) do not disturb on my phone", t)
    if m:
        return lambda: control(f"cmd notification set_dnd {(m.group(1) or m.group(2))}", "Sent do not disturb.")
    m = re.fullmatch(r"open (\w+) on my phone", t)
    if m:
        if m.group(1) not in APPS:
            return lambda: _say(res.failed, f"I can open {', '.join(APPS)} on your phone.", "not listed", "nothing")
        return lambda: control(f"monkey -p {APPS[m.group(1)]} -c android.intent.category.LAUNCHER 1", f"Asked the phone to open {m.group(1)}.")
    m = re.search(r"type on my phone\W+(.+)$", original, re.I)
    if m:
        return lambda: send_text(m.group(1))
    return None


def try_local(t: str, original: str = ""):
    """Do it, or None when the words are not for this feature."""
    todo = job(t, original)
    return todo() if todo else None
