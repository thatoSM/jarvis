"""The Windows calls behind jarvis/control.py. Each get_ returns None when this PC cannot say; off Windows every one does."""
import subprocess
import sys
import time

from . import config
from .winproc import NO_WINDOW

WINDOWS = sys.platform == "win32"


def _run(cmd, timeout=15):
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, errors="replace", timeout=timeout, creationflags=NO_WINDOW)
        return done.stdout if done.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


# ---- sound (Core Audio through pycaw) ----
def _endpoint():
    from pycaw.pycaw import AudioUtilities
    return AudioUtilities.GetSpeakers().EndpointVolume


def get_volume():
    return round(_endpoint().GetMasterVolumeLevelScalar() * 100) if WINDOWS else None


def set_volume(percent):
    _endpoint().SetMasterVolumeLevelScalar(percent / 100, None)


def get_mute():
    return bool(_endpoint().GetMute()) if WINDOWS else None


def set_mute(on):
    _endpoint().SetMute(int(on), None)


def _sessions(app):
    from pycaw.pycaw import AudioUtilities
    return [s for s in AudioUtilities.GetAllSessions() if s.Process and app in s.Process.name().lower()]


def get_app_volume(app):
    found = _sessions(app) if WINDOWS else []
    return round(found[0].SimpleAudioVolume.GetMasterVolume() * 100) if found else None


def set_app_volume(app, percent):
    for s in _sessions(app):
        s.SimpleAudioVolume.SetMasterVolume(percent / 100, None)


_PLAYERS = ("chrome", "msedge", "brave", "firefox", "opera", "spotify", "vlc", "music", "video", "media", "wmplayer")


def sound_playing(seconds=1.0):
    """Is a browser or media player making sound right now? True or False, None when this PC cannot say."""
    if not WINDOWS or config.UNDER_TEST:
        return None
    try:
        from pycaw.pycaw import AudioUtilities, IAudioMeterInformation
        meters = [s._ctl.QueryInterface(IAudioMeterInformation) for s in AudioUtilities.GetAllSessions()
                  if s.Process and any(p in s.Process.name().lower() for p in _PLAYERS)]
        end = time.monotonic() + seconds
        while True:  # one look can land in a silent moment of a song or a sentence
            if any(m.GetPeakValue() > 0.001 for m in meters):
                return True
            if time.monotonic() >= end:
                return False
            time.sleep(0.05)
    except Exception as err:
        print(f"(could not tell whether anything is playing: {err})")
        return None


# ---- screen brightness (DDC/CI, the monitor's own setting) ----
def _monitor(use):
    import ctypes
    from ctypes import wintypes

    class Physical(ctypes.Structure):
        _fields_ = [("handle", wintypes.HANDLE), ("name", wintypes.WCHAR * 128)]
    user32, dxva2 = ctypes.windll.user32, ctypes.windll.dxva2
    monitor = user32.MonitorFromWindow(user32.GetDesktopWindow(), 1)  # the main screen
    found = (Physical * 1)()
    if not dxva2.GetPhysicalMonitorsFromHMONITOR(monitor, 1, found):
        return None
    try:
        return use(dxva2, found[0].handle)
    finally:
        dxva2.DestroyPhysicalMonitors(1, found)


def get_brightness():
    if not WINDOWS:
        return None

    def read(dxva2, handle):
        import ctypes
        low, now, high = ctypes.c_ulong(), ctypes.c_ulong(), ctypes.c_ulong()
        if not dxva2.GetMonitorBrightness(handle, ctypes.byref(low), ctypes.byref(now), ctypes.byref(high)) or high.value == low.value:
            return None
        return round(100 * (now.value - low.value) / (high.value - low.value))
    return _monitor(read)


def set_brightness(percent):
    _monitor(lambda dxva2, handle: dxva2.SetMonitorBrightness(handle, int(percent)))


# ---- dark mode (the two values the Settings app writes) ----
_THEME = r"Software\Microsoft\Windows\CurrentVersion\Themes\Personalize"


def get_dark():
    if not WINDOWS:
        return None
    import winreg
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME) as key:
            return winreg.QueryValueEx(key, "AppsUseLightTheme")[0] == 0
    except OSError:
        return None


def set_dark(on):
    import ctypes
    import winreg
    with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _THEME, 0, winreg.KEY_SET_VALUE) as key:
        for name in ("AppsUseLightTheme", "SystemUsesLightTheme"):
            winreg.SetValueEx(key, name, 0, winreg.REG_DWORD, 0 if on else 1)
    ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, "ImmersiveColorSet", 2, 500, None)  # tell open windows


# ---- power plans ----
def power_plans():
    import re
    out = _run(["powercfg", "/list"]) or ""
    return {name.lower(): guid for guid, name in re.findall(r"([0-9a-f-]{36})\s+\((.+?)\)", out)}


def active_plan():
    import re
    found = re.search(r"[0-9a-f-]{36}", _run(["powercfg", "/getactivescheme"]) or "")
    return found.group(0) if found else None


def set_plan(guid):
    _run(["powercfg", "/setactive", guid])


# ---- screen mode ----
def _devmode():
    import ctypes
    from ctypes import wintypes

    class DevMode(ctypes.Structure):
        _fields_ = [("dmDeviceName", wintypes.WCHAR * 32), ("dmSpecVersion", wintypes.WORD), ("dmDriverVersion", wintypes.WORD),
                    ("dmSize", wintypes.WORD), ("dmDriverExtra", wintypes.WORD), ("dmFields", wintypes.DWORD), ("pad1", ctypes.c_byte * 16),
                    ("dmColor", ctypes.c_short), ("dmDuplex", ctypes.c_short), ("dmYResolution", ctypes.c_short), ("dmTTOption", ctypes.c_short),
                    ("dmCollate", ctypes.c_short), ("dmFormName", wintypes.WCHAR * 32), ("dmLogPixels", wintypes.WORD),
                    ("dmBitsPerPel", wintypes.DWORD), ("dmPelsWidth", wintypes.DWORD), ("dmPelsHeight", wintypes.DWORD),
                    ("dmDisplayFlags", wintypes.DWORD), ("dmDisplayFrequency", wintypes.DWORD), ("tail", ctypes.c_byte * 32)]
    mode = DevMode()
    mode.dmSize = ctypes.sizeof(DevMode)
    return ctypes, mode


def get_mode():
    if not WINDOWS:
        return None
    ctypes, mode = _devmode()
    if not ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode)):
        return None
    return mode.dmPelsWidth, mode.dmPelsHeight, mode.dmDisplayFrequency


def modes():
    found, i = set(), 0
    while WINDOWS:
        ctypes, mode = _devmode()
        if not ctypes.windll.user32.EnumDisplaySettingsW(None, i, ctypes.byref(mode)):
            break
        found.add((mode.dmPelsWidth, mode.dmPelsHeight, mode.dmDisplayFrequency))
        i += 1
    return found


def set_mode(wanted):
    ctypes, mode = _devmode()
    ctypes.windll.user32.EnumDisplaySettingsW(None, -1, ctypes.byref(mode))
    mode.dmPelsWidth, mode.dmPelsHeight, mode.dmDisplayFrequency = wanted
    mode.dmFields = 0x80000 | 0x100000 | 0x400000  # width, height, frequency
    ctypes.windll.user32.ChangeDisplaySettingsW(ctypes.byref(mode), 0)  # 0: for this session only, not saved


# ---- Wi-Fi and Bluetooth radios (the Windows.Devices.Radios API, no administrator) ----
_RADIO = r"""
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$as=([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object { $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait($op,$type){ $t=$as.MakeGenericMethod($type).Invoke($null,@($op)); $t.Wait(8000) | Out-Null; $t.Result }
[Windows.Devices.Radios.Radio,Windows.System.Devices,ContentType=WindowsRuntime] | Out-Null
$radios=Wait ([Windows.Devices.Radios.Radio]::GetRadiosAsync()) ([System.Collections.Generic.IReadOnlyList[Windows.Devices.Radios.Radio]])
$r=$radios | Where-Object { $_.Kind -eq '%KIND%' } | Select-Object -First 1
if(-not $r){ exit 1 }
%DO%
"""


def _radio(kind, action):
    script = _RADIO.replace("%KIND%", {"wifi": "WiFi", "bluetooth": "Bluetooth"}[kind]).replace("%DO%", action)
    return _run(["powershell", "-NoProfile", "-Command", script]) if WINDOWS else None


def get_radio(kind):
    out = (_radio(kind, "Write-Output $r.State") or "").strip()
    return {"On": True, "Off": False}.get(out)


def set_radio(kind, on):
    _radio(kind, f"Wait ($r.SetStateAsync('{'On' if on else 'Off'}')) ([Windows.Devices.Radios.RadioAccessStatus]) | Out-Null")


# ---- saved networks ----
def saved_networks():
    out = _run(["netsh", "wlan", "show", "profiles"]) or ""
    return [line.split(":", 1)[1].strip() for line in out.splitlines() if "All User Profile" in line and ":" in line]


def current_network(wait=0):
    deadline = time.monotonic() + wait
    while True:
        out = _run(["netsh", "wlan", "show", "interfaces"]) or ""
        for line in out.splitlines():
            name, _, value = line.partition(":")
            if name.strip() == "SSID" and value.strip():
                return value.strip()
        if time.monotonic() >= deadline:
            return None
        time.sleep(1)


def connect(name):
    _run(["netsh", "wlan", "connect", f"name={name}"])


# ---- the rest ----
def clipboard_count():
    """A number Windows raises at every copy. None when it cannot be asked."""
    if not WINDOWS or config.UNDER_TEST:
        return None
    import ctypes
    return ctypes.windll.user32.GetClipboardSequenceNumber()


def lock():
    if not WINDOWS:
        return False
    import ctypes
    return bool(ctypes.windll.user32.LockWorkStation())


def sleep():
    import ctypes
    ctypes.windll.powrprof.SetSuspendState(0, 0, 0)


def media_key(key):
    if not WINDOWS:
        return
    import ctypes
    code = {"play": 0xB3, "next": 0xB0, "previous": 0xB1}[key]
    ctypes.windll.user32.keybd_event(code, 0, 0, 0)
    ctypes.windll.user32.keybd_event(code, 0, 2, 0)


def project(mode):
    _run(["DisplaySwitch.exe", f"/{mode}"])


def open_uri(uri):
    if WINDOWS:
        import os
        os.startfile(uri)
