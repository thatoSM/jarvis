"""What the Jarvis app shows. Every number here is read from Windows or from Jarvis's own files on this PC; what cannot be
read is None with the reason, never a made-up value. Nothing is sent anywhere and no port is opened."""
import csv
import json
import subprocess
import sys
import time

from . import config, failures, gpumanager, memory, trace
from .winproc import NO_WINDOW

PARTS = ("pc", "fans", "history", "why", "logs", "memory", "rules", "phone", "storage", "privacy", "settings", "help")
SAMPLE_EVERY = 60  # one line a minute in the timeline
KEEP_DAYS = 7
PC_WORDS = r"\b(pc|computer|processor|cpu|graphics|gpu|ram|memory|disk|drive|storage|fan|temperature|hot|battery|screen|network|driver|bios)\b"


def _state_file():
    return config.DATA_DIR / "app.json"


def state() -> dict:
    try:
        saved = json.loads(_state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        saved = {}
    return {"used": [p for p in saved.get("used", []) if p in PARTS], "all": bool(saved.get("all")), "earth": bool(saved.get("earth")), "calm": bool(saved.get("calm"))}


def _save(value):
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    _state_file().write_text(json.dumps(value), encoding="utf-8")


def use(part: str) -> dict:
    """A part appears the first time you use it, and stays."""
    value = state()
    if part in PARTS and part not in value["used"]:
        value["used"].append(part)
        _save(value)
    return value


def show_all(on: bool) -> dict:
    value = state()
    value["all"] = bool(on)
    _save(value)
    return value


def set_earth(on: bool) -> None:
    value = state()
    value["earth"] = bool(on)
    _save(value)


def set_calm(on: bool) -> None:
    """Less motion in the app: nothing slides or turns quickly."""
    value = state()
    value["calm"] = bool(on)
    _save(value)


def visible() -> list:
    value = state()
    return list(PARTS) if value["all"] else value["used"]


# ---------- this PC ----------
_PC_SCRIPT = r"""
$ErrorActionPreference='SilentlyContinue'
[Console]::OutputEncoding=[Text.Encoding]::UTF8
$o=[ordered]@{}
$o.system=Get-CimInstance Win32_ComputerSystem | Select-Object Name,TotalPhysicalMemory
$o.os=Get-CimInstance Win32_OperatingSystem | Select-Object Caption,Version
$o.cpu=Get-CimInstance Win32_Processor | Select-Object Name,NumberOfCores,NumberOfLogicalProcessors
$o.ram=@(Get-CimInstance Win32_PhysicalMemory | Select-Object Capacity,ConfiguredClockSpeed,DeviceLocator)
$o.board=Get-CimInstance Win32_BaseBoard | Select-Object Manufacturer,Product
$o.bios=Get-CimInstance Win32_BIOS | Select-Object SMBIOSBIOSVersion,Manufacturer
$o.drives=@(Get-CimInstance Win32_DiskDrive | Select-Object Model,Size)
$o.video=@(Get-CimInstance Win32_VideoController | Select-Object Name,CurrentHorizontalResolution,CurrentVerticalResolution,CurrentRefreshRate,DriverVersion)
$o.network=@(Get-CimInstance Win32_NetworkAdapter -Filter 'PhysicalAdapter=True' | Select-Object Name,NetEnabled)
$o.devices=@(Get-PnpDevice -PresentOnly -Class USB,Bluetooth,Camera,HIDClass,Printer | Where-Object FriendlyName | Select-Object -ExpandProperty FriendlyName -Unique)
$o | ConvertTo-Json -Depth 4 -Compress
"""


def _run(cmd, timeout=20):
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=timeout, creationflags=NO_WINDOW)
        return done.stdout.strip() if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _windows_inventory():
    if sys.platform != "win32":
        return None
    out = _run(["powershell", "-NoProfile", "-Command", _PC_SCRIPT], 40)
    try:
        return json.loads(out.splitlines()[-1])
    except (AttributeError, ValueError, IndexError):
        return None


def _list(value):
    return value if isinstance(value, list) else [value] if value else []


def _gb(n):
    return f"{int(n) / 1024 ** 3:.0f} GB" if n else None


def _sound():
    try:
        import sounddevice
        mic, out = sounddevice.default.device
        return sounddevice.query_devices(mic)["name"], sounddevice.query_devices(out)["name"]
    except Exception:
        return None, None


def pc_info(inventory=None) -> list:
    """[[card title, [[name, value or "not available: why"], ...]], ...]"""
    found = inventory if inventory is not None else _windows_inventory()
    why = "not available: Windows did not answer"
    if found is None:
        return [["This PC", [["Details", why]]]]
    system, osys, cpu = found.get("system") or {}, found.get("os") or {}, found.get("cpu") or {}
    board, bios, ram = found.get("board") or {}, found.get("bios") or {}, _list(found.get("ram"))
    mic, speakers = _sound()
    card = gpu_read()

    def row(name, value):
        return [name, str(value) if value not in (None, "", []) else why]
    cards = [
        ["This PC", [row("Name", system.get("Name")), row("Windows", f"{osys.get('Caption', '')} {osys.get('Version', '')}".strip()),
                     row("Motherboard", f"{board.get('Manufacturer', '')} {board.get('Product', '')}".strip()), row("BIOS", bios.get("SMBIOSBIOSVersion"))]],
        ["Processor", [row("Model", cpu.get("Name")), row("Cores", cpu.get("NumberOfCores")), row("Threads", cpu.get("NumberOfLogicalProcessors"))]],
        ["Graphics", [row("Card", card.get("name") or ", ".join(v.get("Name", "") for v in _list(found.get("video")))),
                      row("Video memory", f"{card['memory_total'] / 1024:.0f} GB" if card.get("memory_total") else None), row("Driver", card.get("driver"))]],
        ["Memory", [row("Total", _gb(system.get("TotalPhysicalMemory")))]
         + [row(s.get("DeviceLocator") or f"Stick {i + 1}", f"{_gb(s.get('Capacity'))} at {s.get('ConfiguredClockSpeed')} MHz") for i, s in enumerate(ram)]],
        ["Drives", [row(d.get("Model") or "Drive", _gb(d.get("Size"))) for d in _list(found.get("drives"))] or [["Drives", why]]],
        ["Screens", [row(v.get("Name") or "Screen", f"{v['CurrentHorizontalResolution']} x {v['CurrentVerticalResolution']} at {v.get('CurrentRefreshRate')} Hz")
                     for v in _list(found.get("video")) if v.get("CurrentHorizontalResolution")] or [["Screens", why]]],
        ["Network and sound", [row(n.get("Name") or "Adapter", "on" if n.get("NetEnabled") else "off") for n in _list(found.get("network"))]
         + [row("Microphone", mic), row("Speakers", speakers)]],
        ["Connected devices", [[str(d), "connected"] for d in _list(found.get("devices"))] or [["Devices", why]]],
    ]
    return cards


def gpu_read(run=_run) -> dict:
    """The graphics card's own readings from nvidia-smi. {} when there is none."""
    out = run(["nvidia-smi", "--query-gpu=name,temperature.gpu,utilization.gpu,memory.used,memory.total,fan.speed,driver_version",
               "--format=csv,noheader,nounits"], 8)
    if not out:
        return {}
    cells = [c.strip() for c in out.splitlines()[0].split(",")]
    if len(cells) != 7:
        return {}

    def number(text):
        try:
            return float(text)
        except ValueError:
            return None
    return {"name": cells[0], "temp": number(cells[1]), "load": number(cells[2]), "memory_used": number(cells[3]),
            "memory_total": number(cells[4]), "fan": number(cells[5]), "driver": cells[6]}


def sensors(run=_run) -> dict:
    """Temperatures and fan speeds, only when LibreHardwareMonitor is running and sharing them through WMI."""
    if sys.platform != "win32" and run is _run:
        return {}
    out = run(["powershell", "-NoProfile", "-Command", "Get-CimInstance -Namespace root/LibreHardwareMonitor -ClassName Sensor -ErrorAction Stop | "
               "Where-Object { $_.SensorType -in 'Temperature','Fan' } | Select-Object Name,SensorType,Value,Identifier | ConvertTo-Json -Compress"], 10)
    try:
        found = _list(json.loads(out))
    except (TypeError, ValueError):
        return {}
    cpu = [s["Value"] for s in found if s["SensorType"] == "Temperature" and "cpu" in str(s.get("Identifier", "")).lower()]
    fans = [[s["Name"], round(s["Value"])] for s in found if s["SensorType"] == "Fan"]
    return {"cpu_temp": round(max(cpu), 1) if cpu else None, "fans": fans}


_net = None  # (time, bytes received, bytes sent) at the last reading
_board = (0.0, {})


def network(now, counters=None):
    """[MB/s down, MB/s up] since the last call; None on the first one."""
    global _net
    if counters is None:
        import psutil
        counters = psutil.net_io_counters()
    last, _net = _net, (now, counters.bytes_recv, counters.bytes_sent)
    if not last or now <= last[0]:
        return None
    return [max(0, _net[i] - last[i]) / (now - last[0]) / 1024 ** 2 for i in (1, 2)]


def _sensors_now_and_then(every=15):
    """Asking for temperatures starts PowerShell, so not on every reading."""
    global _board
    if time.monotonic() - _board[0] > every or not _board[0]:
        _board = (time.monotonic(), sensors())
    return _board[1]


def live(gpu=None, board=None) -> dict:
    import psutil
    mem, disk = psutil.virtual_memory(), psutil.disk_usage("C:\\" if sys.platform == "win32" else "/")
    gpu = gpu_read() if gpu is None else gpu
    board = _sensors_now_and_then() if board is None else board
    return {"cpu": psutil.cpu_percent(interval=0.1), "ram_used": mem.used / 1024 ** 3, "ram_total": mem.total / 1024 ** 3,
            "disk_free": disk.free / 1024 ** 3, "disk_total": disk.total / 1024 ** 3, "gpu": gpu,
            "cpu_temp": board.get("cpu_temp"), "fans": board.get("fans") or [],
            "why_no_temp": "" if board else "start LibreHardwareMonitor to read temperatures and fans", "game": gpumanager.game_running()}


# ---------- the timeline ----------
def _samples_file():
    return config.DATA_DIR / "app-samples.csv"


def sample(now, reading) -> None:
    """Append one reading, at most once a minute, and drop what is older than 7 days."""
    rows = samples(now)
    if rows and now - rows[-1][0] < SAMPLE_EVERY:
        return
    rows.append([now, reading["cpu"], reading["cpu_temp"], reading["gpu"].get("temp")])
    config.DATA_DIR.mkdir(parents=True, exist_ok=True)
    with open(_samples_file(), "w", newline="", encoding="utf-8") as f:
        csv.writer(f).writerows(["" if v is None else v for v in row] for row in rows)


def samples(now=None) -> list:
    now = time.time() if now is None else now
    try:
        with open(_samples_file(), newline="", encoding="utf-8") as f:
            rows = [[float(v) if v else None for v in row] for row in csv.reader(f) if len(row) == 4]
    except (OSError, ValueError):
        return []
    return [r for r in rows if r[0] and now - r[0] <= KEEP_DAYS * 86400]


# ---------- what Jarvis did ----------
def history(limit=200) -> list:
    """The traces, newest first: what you said, what he said, and the proof."""
    lines = []
    for path in reversed(trace.files()):
        try:
            lines += path.read_text(encoding="utf-8").splitlines()
        except OSError:
            pass
    out = []
    for text in reversed(lines[-limit:]):
        try:
            out.append(json.loads(text))
        except ValueError:
            pass
    return out


def logs() -> list:
    """Errors first."""
    rows = [{"time": e["time"], "bad": e.get("ending") == "failed",
             "text": f"{e.get('heard', '')} -> {e.get('said', '')}",
             "detail": "; ".join(f"{t['tool']}: {t['status']} {t.get('reason', '')}".strip() for t in e.get("tools", []))} for e in history(100)]
    return sorted(rows, key=lambda r: not r["bad"])


def last_problem() -> str:
    for e in history(200):
        if e.get("ending") == "failed":
            return json.dumps(e, indent=2, ensure_ascii=False)
    return ""


def facts() -> list:
    return [list(f) for f in memory.all_facts()]


def delete_history() -> str:
    """The timeline's samples, the traces and the saved failures."""
    gone = 0
    for path in [_samples_file(), *trace.files()]:
        if path.exists():
            path.unlink()
            gone += 1
    gone += failures.delete_all()
    return "Deleted." if gone else "There was nothing to delete."
