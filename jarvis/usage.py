"""Usage, care and internet. Everything stays on this PC: only the program's name and seconds are counted (never window titles or
contents). Alerts only for real problems, once each. Clean-up shows the list first and moves files to the Recycle Bin."""
import json
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from . import config, confirm, gpu, identity
from . import result as res
from .winproc import NO_WINDOW

SAMPLE, AWAY = 5, 300  # seconds between looks; this long untouched and then back = one pickup
OLD_DAYS, BIG_BYTES = 90, 500 * 1024 ** 2
_lock = threading.Lock()
_thread = {"it": None}
_alerted = set()
_dropouts = []  # times the internet stopped answering, this run


def _say(maker, text, *more):
    return maker(text, *more, say=text)


def _file():
    return config.DATA_DIR / "usage.json"


def load() -> dict:
    try:
        return json.loads(_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {"days": {}, "limits": {}}


def save(data):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _file().write_text(json.dumps(data), encoding="utf-8")


# ---------- counting ----------
def front_app():
    """The program in front ("chrome"), or None."""
    if sys.platform != "win32":
        return None
    import ctypes
    import psutil
    pid = ctypes.c_ulong()
    ctypes.windll.user32.GetWindowThreadProcessId(ctypes.windll.user32.GetForegroundWindow(), ctypes.byref(pid))
    try:
        return psutil.Process(pid.value).name().lower().removesuffix(".exe")
    except Exception:
        return None


def idle_seconds():
    if sys.platform != "win32":
        return 0.0
    import ctypes

    class Last(ctypes.Structure):
        _fields_ = [("size", ctypes.c_uint), ("time", ctypes.c_uint)]
    last = Last(8, 0)
    ctypes.windll.user32.GetLastInputInfo(ctypes.byref(last))
    return (ctypes.windll.kernel32.GetTickCount() - last.time) / 1000


def record(app, idle, was_away, now=None, seconds=SAMPLE, notify=lambda text: None):
    """One look. Returns True while you are away. Warns once a day when an app passes its limit."""
    local = time.localtime(now)
    if idle >= AWAY:
        return True
    with _lock:
        data = load()
        day = data["days"].setdefault(time.strftime("%Y-%m-%d", local), {"apps": {}, "hours": {}, "pickups": 0, "warned": []})
        if was_away:
            day["pickups"] += 1
        if app:
            day["apps"][app] = day["apps"].get(app, 0) + seconds
            hour = str(local.tm_hour)
            day["hours"][hour] = day["hours"].get(hour, 0) + seconds
            limit = data["limits"].get(app)
            if limit and day["apps"][app] >= limit * 60 and app not in day["warned"]:
                day["warned"].append(app)
                notify(f"You have used {app} for {limit} minutes today.")
        save(data)
    return False


def problems(reading) -> list:
    """(key, sentence) for what is really wrong now."""
    out = []
    if reading.get("gpu_temp") is not None and reading["gpu_temp"] >= config.GPU_WARN_C:
        out.append(("hot", f"The graphics card is at {reading['gpu_temp']:.0f} degrees."))
    if reading.get("disk_used") is not None and reading["disk_used"] >= 92:
        out.append(("full", f"Drive C is {reading['disk_used']:.0f} percent full."))
    if reading.get("online") is False:
        out.append(("offline", "The internet is down."))
    return out


def alert(reading, notify):
    found = dict(problems(reading))
    for key, sentence in found.items():
        if key not in _alerted:
            _alerted.add(key)
            notify(sentence)
    _alerted.intersection_update(found)  # it may warn again only after it has gone away


def _popup(text):
    print(f"[alert] {text}")
    if sys.platform == "win32" and not config.UNDER_TEST:
        script = ("Add-Type -AssemblyName System.Windows.Forms,System.Drawing; $n=New-Object System.Windows.Forms.NotifyIcon; "
                  "$n.Icon=[System.Drawing.SystemIcons]::Information; $n.Visible=$true; $n.ShowBalloonTip(8000,$env:JARVIS_NAME,$env:JARVIS_ALERT,'Info'); "
                  "Start-Sleep 9; $n.Dispose()")
        import os
        subprocess.Popen(["powershell", "-NoProfile", "-Command", script], env={**os.environ, "JARVIS_ALERT": identity.show(text), "JARVIS_NAME": identity.name()}, creationflags=NO_WINDOW)


def ping(host="1.1.1.1", port=443, timeout=2.0):
    """Milliseconds to open a connection, or None. No administrator needed."""
    start = time.perf_counter()
    try:
        with socket.create_connection((host, port), timeout):
            return (time.perf_counter() - start) * 1000
    except OSError:
        return None


def reading():
    import psutil
    card = gpu.read()
    online = ping() is not None
    if not online:
        _dropouts.append(time.time())
    return {"gpu_temp": card.temp_c if card else None, "online": online,
            "disk_used": psutil.disk_usage("C:\\" if sys.platform == "win32" else "/").percent}


def _loop():
    from . import features
    away, last_check = False, 0.0
    while features.on("usage"):
        try:
            away = record(front_app(), idle_seconds(), away, notify=_popup)
            if time.time() - last_check > 60:
                last_check = time.time()
                alert(reading(), _popup)
        except Exception as err:
            print(f"(usage counting failed: {err})")
        time.sleep(SAMPLE)
    _thread["it"] = None


def start():
    """Counting begins only while the feature is on, and ends when it is switched off."""
    if config.UNDER_TEST or _thread["it"] is not None:
        return
    _thread["it"] = threading.Thread(target=_loop, daemon=True, name="usage")
    _thread["it"].start()


# ---------- what it tells you ----------
def _time(seconds):
    hours, minutes = int(seconds // 3600), int(seconds % 3600 // 60)
    return (f"{hours} hour{'s' if hours != 1 else ''} " if hours else "") + f"{minutes} minute{'s' if minutes != 1 else ''}"


def today():
    day = load()["days"].get(time.strftime("%Y-%m-%d"))
    if not day or not day["apps"]:
        return _say(res.ok, "I have no usage counted for today yet.", "your usage file")
    top = sorted(day["apps"].items(), key=lambda a: -a[1])[:3]
    peak = max(day["hours"].items(), key=lambda h: h[1])[0]
    return _say(res.ok, f"Today: {_time(sum(day['apps'].values()))}. Most used: {', '.join(f'{a} {_time(s)}' for a, s in top)}. "
                        f"Busiest hour {peak}:00, {day['pickups']} pickups.", "your usage file")


def set_limit(app, minutes):
    with _lock:
        data = load()
        if minutes:
            data["limits"][app] = minutes
        else:
            data["limits"].pop(app, None)
        save(data)
    return _say(res.ok, f"I will warn you after {minutes} minutes of {app} a day." if minutes else f"No limit on {app} now.", "read the file back")


def delete_usage():
    if not confirm.ask("Delete all your usage records?"):
        return _say(res.refused, "I kept your usage records.", "user_no")
    _file().unlink(missing_ok=True)
    return _say(res.ok, "Your usage records are deleted.", "the file is gone")


def old_files(folder=None, now=None):
    """Files in Downloads not touched for 90 days, biggest first: [(path, bytes)]."""
    folder = Path(folder or Path.home() / "Downloads")
    now = now or time.time()
    found = []
    if folder.is_dir():
        for path in folder.iterdir():
            try:
                info = path.stat()
            except OSError:
                continue
            if path.is_file() and now - max(info.st_mtime, info.st_atime) > OLD_DAYS * 86400:
                found.append((path, info.st_size))
    return sorted(found, key=lambda f: -f[1])


def big_files(folders=None, limit=5):
    found = []
    for folder in folders or [Path.home() / n for n in ("Downloads", "Documents", "Desktop", "Videos", "Pictures")]:
        for path in Path(folder).rglob("*"):
            try:
                if path.is_file() and path.stat().st_size >= BIG_BYTES:
                    found.append((path, path.stat().st_size))
            except OSError:
                pass
    return sorted(found, key=lambda f: -f[1])[:limit]


def recycle(paths) -> bool:
    """To the Recycle Bin, never a permanent delete."""
    if sys.platform != "win32":
        return False
    import ctypes
    from ctypes import wintypes

    class Op(ctypes.Structure):
        _fields_ = [("hwnd", wintypes.HWND), ("func", wintypes.UINT), ("src", wintypes.LPCWSTR), ("dst", wintypes.LPCWSTR),
                    ("flags", wintypes.WORD), ("aborted", wintypes.BOOL), ("maps", ctypes.c_void_p), ("title", wintypes.LPCWSTR)]
    source = ctypes.create_unicode_buffer("\0".join(str(p) for p in paths) + "\0\0")
    # FO_DELETE with ALLOWUNDO | NOCONFIRMATION | SILENT | NOERRORUI, and WANTNUKEWARNING so nothing is destroyed silently
    op = Op(None, 3, ctypes.cast(source, wintypes.LPCWSTR), None, 0x40 | 0x10 | 0x4 | 0x400 | 0x4000, False, None, None)
    return ctypes.windll.shell32.SHFileOperationW(ctypes.byref(op)) == 0 and not op.aborted


def clean_up():
    files = old_files()
    if not files:
        return _say(res.ok, f"Nothing in Downloads is older than {OLD_DAYS} days.", "looked in Downloads")
    size = sum(s for _, s in files) / 1024 ** 3
    print("Old downloads:")
    for path, bytes_ in files:
        print(f"  {bytes_ / 1024 ** 2:8.1f} MB  {path.name}")
    names = ", ".join(p.name for p, _ in files[:3])
    if not confirm.ask(f"Move {len(files)} old downloads, {size:.1f} GB, to the Recycle Bin? The biggest are {names}. The full list is on screen."):
        return _say(res.refused, "I moved nothing.", "user_no")
    recycle([p for p, _ in files])
    left = sum(p.exists() for p, _ in files)
    if left:
        return _say(res.partial if left < len(files) else res.failed, f"{len(files) - left} files are in the Recycle Bin; {left} would not move.",
                    "some still exist", "checked each file")
    return _say(res.ok, f"Moved {len(files)} files to the Recycle Bin.", "checked each file is gone")


def care():
    import psutil
    disk = psutil.disk_usage("C:\\" if sys.platform == "win32" else "/")
    memory = psutil.virtual_memory()
    old = old_files()
    return _say(res.ok, f"Drive C has {disk.free / 1024 ** 3:.0f} gigabytes free. Memory is {memory.percent:.0f} percent used. "
                        f"{len(old)} downloads are older than {OLD_DAYS} days.", "read the disk, memory and Downloads")


def biggest():
    found = big_files()
    if not found:
        return _say(res.ok, "I found no file over 500 megabytes in your own folders.", "looked in your folders")
    return _say(res.ok, "Biggest files: " + ", ".join(f"{p.name}, {s / 1024 ** 3:.1f} gigabytes" for p, s in found) + ".", "looked in your folders")


def wifi():
    """{"signal": 80, "link": 144.4} from Windows, or {} (cable, or cannot be read)."""
    if sys.platform != "win32":
        return {}
    try:
        out = subprocess.run(["netsh", "wlan", "show", "interfaces"], capture_output=True, text=True, errors="replace", timeout=8,
                             creationflags=NO_WINDOW).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    signal, link = re.search(r"Signal\s*:\s*(\d+)%", out), re.search(r"Receive rate \(Mbps\)\s*:\s*([\d.]+)", out)
    return {"signal": int(signal.group(1)), "link": float(link.group(1))} if signal and link else {}


def router():
    import psutil  # noqa: F401
    try:
        out = subprocess.run(["powershell", "-NoProfile", "-Command", "(Get-NetRoute -DestinationPrefix '0.0.0.0/0' | Sort-Object RouteMetric | Select-Object -First 1).NextHop"],
                             capture_output=True, text=True, timeout=10, creationflags=NO_WINDOW).stdout.strip()
        return out or None
    except (OSError, subprocess.SubprocessError):
        return None


def why_slow(radio, router_ms, net_ms, site_ms=None):
    """One sentence naming the bottleneck, from what was measured."""
    if net_ms is None:
        return "The internet is not answering at all."
    if radio and (radio["signal"] < 50 or radio["link"] < 30):
        return f"The Wi-Fi link is the weak part: signal {radio['signal']} percent, {radio['link']:.0f} megabits."
    if router_ms is not None and router_ms > 30:
        return f"Your router is slow to answer, {router_ms:.0f} milliseconds."
    if net_ms > 150:
        return f"The line past your router is slow, {net_ms:.0f} milliseconds."
    return "The connection looks fine from here, so a slow page is most likely that website."


def internet():
    import psutil
    before = psutil.net_io_counters()
    time.sleep(1)
    after = psutil.net_io_counters()
    down, up = ((after.bytes_recv - before.bytes_recv) * 8 / 1e6, (after.bytes_sent - before.bytes_sent) * 8 / 1e6)
    gateway, radio = router(), wifi()
    router_ms = ping(gateway, 80, 1.0) if gateway else None
    delay = ping()
    text = (f"Right now {down:.1f} megabits down, {up:.1f} up. "
            + (f"Delay {delay:.0f} milliseconds. " if delay else "") + why_slow(radio, router_ms, delay))
    return _say(res.ok, text, "measured just now")


def dropouts():
    return _say(res.ok, f"{len(_dropouts)} dropouts seen since I started counting.", "checked once a minute")


SPEED_PAGE = "https://fast.com/"  # starts by itself and shows one number; run by Netflix
SPEED_SECONDS = 45


def _read_speed(page):
    """(number, unit) once the page says it has finished."""
    page.goto(SPEED_PAGE, wait_until="domcontentloaded", timeout=15000)
    page.wait_for_selector("#speed-value.succeeded", timeout=SPEED_SECONDS * 1000)
    return page.inner_text("#speed-value").strip(), page.inner_text("#speed-units").strip()


def speed_test():
    from .browser import engine
    try:
        with engine.hidden("speed"):
            number, unit = engine.on_page(_read_speed, SPEED_SECONDS + 20)
        float(number)
    except Exception as err:
        print(f"(speed test failed: {str(err).splitlines()[0][:150] if str(err) else type(err).__name__})")
        return _say(res.failed, "The speed test did not finish, so I have no number.", "no result", "fast.com")
    words = {"Kbps": "kilobits", "Mbps": "megabits", "Gbps": "gigabits"}.get(unit, unit)
    return _say(res.ok, f"Your download speed is {number} {words} per second.", "read from fast.com")


COMMANDS = [
    (r"(?:how long (?:have i been|was i) on (?:the )?(?:pc|computer)(?: today)?|my (?:screen time|usage)(?: today)?|what did i use (?:the )?most(?: today)?)", lambda m: today()),
    (r"limit (\w[\w ]*?) to (\d+) minutes(?: a day)?", lambda m: set_limit(m.group(1), int(m.group(2)))),
    (r"remove (?:the )?limit (?:on|for) (\w[\w ]*)", lambda m: set_limit(m.group(1), 0)),
    (r"delete (?:my )?usage(?: records| data)?", lambda m: delete_usage()),
    (r"(?:clean up|clean)(?: (?:the |my )?(?:pc|computer|downloads))", lambda m: clean_up()),
    (r"(?:pc care|how is my storage|check (?:the )?(?:pc|computer) care)", lambda m: care()),
    (r"(?:show |find )?(?:my )?(?:biggest|big) files", lambda m: biggest()),
    (r"(?:why is (?:the |my )?internet slow|how is (?:the |my )?internet|internet speed now)", lambda m: internet()),
    (r"(?:any )?(?:internet )?dropouts", lambda m: dropouts()),
    (r"(?:run a |do a )?speed ?test", lambda m: speed_test()),
]


def job(t: str, original: str = ""):
    """Only called while "usage" is on. None = not one of ours."""
    for pattern, run in COMMANDS:
        m = re.fullmatch(pattern, t)
        if m:
            def todo(run=run, m=m):
                try:
                    return run(m)
                except Exception as err:
                    return _say(res.failed, "I could not read that on this PC.", str(err)[:100], "nothing")
            return todo
    return None


def try_local(t: str, original: str = ""):
    """What "usage" answers, or None."""
    todo = job(t, original)
    return todo() if todo else None

