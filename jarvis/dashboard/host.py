"""Every touch of the real computer goes through this one class, so the rest of the dashboard can be tested with a
fake PC (tests/test_dashboard.py) and so you can read in ONE place what Jarvis looks at.
It only READS, except the few methods named in actions.py (close a program, delete old temp files, ...).
No shell is ever used: commands are lists of fixed words, run with a timeout."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path
from ..winproc import NO_WINDOW

IS_WINDOWS = sys.platform == "win32"
SKIP_DIRS = {"appdata", "node_modules", ".git", "venv", ".venv", "site-packages", "__pycache__", "$recycle.bin", "windows",
             "program files", "program files (x86)", "programdata", "library", ".cache", ".cargo", ".rustup", ".nuget",
             ".gradle", ".npm", ".conda", "anaconda3", "miniconda3", "dist", "build", "target"}
# Programs Jarvis will never close, whatever the model asks (also anything not owned by you is refused)
PROTECTED_PROGRAMS = {"explorer.exe", "winlogon.exe", "csrss.exe", "wininit.exe", "services.exe", "lsass.exe", "svchost.exe",
                      "system", "smss.exe", "dwm.exe", "taskmgr.exe", "powershell.exe", "pwsh.exe", "cmd.exe",
                      "windowsterminal.exe", "conhost.exe", "ollama.exe", "ollama app.exe"}


class Host:
    """The real PC. Tests replace this whole class with a fake."""

    windows = IS_WINDOWS

    # ---- basics ----
    def now(self):
        return time.time()

    def run(self, args, timeout=8, encoding="utf-8"):
        """Run one fixed command. Returns (exit code, text). Never raises: a missing program is (127, "")."""
        try:
            done = subprocess.run(args, capture_output=True, timeout=timeout, stdin=subprocess.DEVNULL,
                                  creationflags=NO_WINDOW)
        except (OSError, subprocess.TimeoutExpired):
            return 127, ""
        return done.returncode, done.stdout.decode(encoding, errors="replace")

    def which(self, name):
        return shutil.which(name)

    def tcp(self, host, port, timeout=1.5):
        try:
            with socket.create_connection((host, port), timeout=timeout):
                return True
        except OSError:
            return False

    def http_json(self, url, timeout=2.0, data=None):
        """GET (or POST when data is given) a URL and parse the JSON answer. Returns None on any problem."""
        try:
            body = json.dumps(data).encode() if data is not None else None
            request = urllib.request.Request(url, data=body, headers={"Content-Type": "application/json"} if body else {})
            with urllib.request.urlopen(request, timeout=timeout) as response:
                raw = response.read()
            return json.loads(raw) if raw.strip() else {}
        except Exception:
            return None

    # ---- psutil: memory, disks, processes, network ----
    def memory(self):
        import psutil
        vm, sw = psutil.virtual_memory(), psutil.swap_memory()
        return {"total": vm.total, "used": vm.total - vm.available, "percent": round((vm.total - vm.available) / vm.total * 100, 1),
                "swap_used": sw.used, "swap_total": sw.total}

    def cpu(self):
        import psutil
        return {"cores": psutil.cpu_count(logical=False), "threads": psutil.cpu_count(), "percent": psutil.cpu_percent(interval=0.3)}

    def disks(self):
        import psutil
        found = []
        for part in psutil.disk_partitions(all=False):
            if "cdrom" in part.opts or not part.fstype:
                continue
            try:
                use = psutil.disk_usage(part.mountpoint)
            except OSError:
                continue
            found.append({"mount": part.mountpoint, "fstype": part.fstype, "total": use.total, "free": use.free})
        return found

    def processes(self):
        """[{name, pid, rss, mine}] for every process we may look at. `mine` = owned by the current user."""
        import psutil
        me = psutil.Process().username()
        out = []
        for proc in psutil.process_iter(["name", "pid", "memory_info", "username"]):
            info = proc.info
            if not info.get("name") or not info.get("memory_info"):
                continue
            out.append({"name": info["name"], "pid": info["pid"], "rss": info["memory_info"].rss,
                        "mine": info.get("username") == me})
        return out

    def windows_of(self, name):
        """Handles of the visible windows that belong to the program called `name`. Empty off Windows."""
        import psutil
        from .. import winfocus
        found = winfocus.windows()
        if not found:
            return []
        import ctypes
        from ctypes import wintypes
        out = []
        for handle, _ in found:
            pid = wintypes.DWORD()
            ctypes.windll.user32.GetWindowThreadProcessId(handle, ctypes.byref(pid))
            try:
                # WHY without ".exe": "close notepad" matched no program, and only one of two Notepad windows was then closed
                if pid.value != os.getpid() and psutil.Process(pid.value).name().lower().removesuffix(".exe") == name.lower().removesuffix(".exe"):
                    out.append(handle)
            except psutil.Error:
                pass
        return out

    def terminate_named(self, name):
        """Politely ask every program of yours with this exact name to close. Returns how many were asked."""
        import psutil
        me = psutil.Process().username()
        count = 0
        for proc in psutil.process_iter(["name", "username"]):
            if proc.info.get("name") == name and proc.info.get("username") == me and proc.pid != os.getpid():
                try:
                    proc.terminate()  # WM_CLOSE-like on Windows is not available; terminate = normal end request
                    count += 1
                except psutil.Error:
                    pass
        return count

    def interfaces(self):
        import psutil
        stats, addrs = psutil.net_if_stats(), psutil.net_if_addrs()
        found = []
        for name, stat in stats.items():
            ips = [a.address for a in addrs.get(name, []) if a.family == socket.AF_INET and not a.address.startswith("127.")]
            if stat.isup and ips:
                found.append({"name": name, "ip": ips[0], "speed_mbps": stat.speed})
        return found

    def sensors(self):
        """{label: celsius} from psutil (Linux) or {} (Windows has no built-in reading)."""
        import psutil
        fn = getattr(psutil, "sensors_temperatures", None)
        out = {}
        for chip, entries in (fn() if fn else {}).items():
            for entry in entries:
                out[f"{chip} {entry.label}".strip()] = entry.current
        return out

    # ---- Windows only ----
    def uninstall_entries(self):
        if not IS_WINDOWS:
            return []
        import winreg
        found = {}
        for hive, path in ((winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                           (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                           (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")):
            try:
                root = winreg.OpenKey(hive, path)
            except OSError:
                continue
            with root:
                for i in range(winreg.QueryInfoKey(root)[0]):
                    try:
                        with winreg.OpenKey(root, winreg.EnumKey(root, i)) as key:
                            values = {}
                            for field in ("DisplayName", "DisplayVersion", "Publisher", "SystemComponent", "ParentKeyName", "EstimatedSize"):
                                try:
                                    values[field] = winreg.QueryValueEx(key, field)[0]
                                except OSError:
                                    pass
                    except OSError:
                        continue
                    if values.get("DisplayName") and not values.get("SystemComponent") and not values.get("ParentKeyName"):
                        found[values["DisplayName"].strip()] = {"name": values["DisplayName"].strip(), "version": str(values.get("DisplayVersion", "")),
                                                                "publisher": values.get("Publisher", ""), "size_kb": values.get("EstimatedSize", 0)}
        return list(found.values())

    def startup_entries(self):
        """Programs that start with Windows: Run keys and Startup folders, with whether Windows has them switched on."""
        if not IS_WINDOWS:
            return []
        import winreg
        out = []
        for scope, hive, hkey in (("user", winreg.HKEY_CURRENT_USER, "HKCU"), ("machine", winreg.HKEY_LOCAL_MACHINE, "HKLM")):
            for sub, approved in ((r"Software\Microsoft\Windows\CurrentVersion\Run", "Run"),
                                  (r"Software\Wow6432Node\Microsoft\Windows\CurrentVersion\Run", "Run32")):
                enabled = self._approved(hive, approved)
                try:
                    key = winreg.OpenKey(hive, sub)
                except OSError:
                    continue
                with key:
                    for i in range(winreg.QueryInfoKey(key)[1]):
                        name, command, _ = winreg.EnumValue(key, i)
                        out.append({"name": name, "command": str(command)[:200], "scope": scope, "source": f"{hkey} Run",
                                    "enabled": enabled.get(name, True)})
        for scope, base in (("user", os.environ.get("APPDATA")), ("machine", os.environ.get("PROGRAMDATA"))):
            if not base:
                continue
            folder = Path(base) / "Microsoft" / "Windows" / "Start Menu" / "Programs" / "Startup"
            hive = winreg.HKEY_CURRENT_USER if scope == "user" else winreg.HKEY_LOCAL_MACHINE
            enabled = self._approved(hive, "StartupFolder")
            if folder.is_dir():
                for item in folder.iterdir():
                    if item.name.lower() != "desktop.ini":
                        out.append({"name": item.name, "command": str(item), "scope": scope, "source": "Startup folder",
                                    "enabled": enabled.get(item.name, True)})
        return out

    def _approved(self, hive, which):
        """Task Manager's on/off switch for startup programs lives in StartupApproved: first byte 2 or 6 = on, 3 = off."""
        import winreg
        try:
            key = winreg.OpenKey(hive, rf"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\{which}")
        except OSError:
            return {}
        states = {}
        with key:
            for i in range(winreg.QueryInfoKey(key)[1]):
                name, data, _ = winreg.EnumValue(key, i)
                states[name] = not (isinstance(data, bytes) and data[:1] in (b"\x03", b"\x07"))
        return states

    def set_startup_enabled(self, entry, enabled):
        """Flip Task Manager's switch for one of YOUR startup programs (needs no admin). Reversible."""
        import winreg
        which = {"HKCU Run": "Run", "Startup folder": "StartupFolder"}[entry["source"]]
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER,
                              rf"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\{which}") as key:
            data = (b"\x02" if enabled else b"\x03") + b"\x00" * 11  # 12 bytes: state + 11 zeros (disable time stays 0)
            winreg.SetValueEx(key, entry["name"], 0, winreg.REG_BINARY, data)

    def logon_tasks(self):
        """Task Scheduler tasks that run at logon (that is where Jarvis autostart lives too)."""
        if not IS_WINDOWS:
            return []
        code, text = self.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-Command",
                               "Get-ScheduledTask | Where-Object { $_.State -ne 'Disabled' -and ($_.Triggers | Where-Object "
                               "{ $_.CimClass.CimClassName -eq 'MSFT_TaskLogonTrigger' }) } | "
                               "Select-Object TaskName | ConvertTo-Json -Compress"], timeout=25)
        try:
            data = json.loads(text) if code == 0 and text.strip() else []
        except ValueError:
            return []
        return [d["TaskName"] for d in ([data] if isinstance(data, dict) else data)]

    def services(self):
        if not IS_WINDOWS:
            return []
        import psutil
        out = []
        for svc in psutil.win_service_iter():
            try:
                info = svc.as_dict()
            except Exception:
                continue
            out.append({"name": info["name"], "display": info["display_name"], "status": info["status"], "start": info["start_type"]})
        return out

    # ---- files and git ----
    def find_git_repos(self, roots, max_depth=3, budget_seconds=6.0, limit=40):
        """Folders with a .git inside, searched breadth-first below `roots`. Stops at the time budget."""
        end = time.time() + budget_seconds
        seen, found = set(), []
        queue = [(Path(r), 0) for r in roots if r and Path(r).is_dir()]
        while queue and time.time() < end and len(found) < limit:
            folder, depth = queue.pop(0)
            try:
                real = folder.resolve()
            except OSError:
                continue
            if real in seen:
                continue
            seen.add(real)
            try:
                entries = list(os.scandir(folder))
            except OSError:
                continue
            if any(e.name == ".git" for e in entries):
                found.append(str(folder))
                continue  # a repo's sub-folders are not separate projects
            if depth >= max_depth:
                continue
            for entry in entries:
                try:
                    if entry.is_dir(follow_symlinks=False) and entry.name.lower() not in SKIP_DIRS and not entry.name.startswith("."):
                        queue.append((Path(entry.path), depth + 1))
                except OSError:
                    pass
        return found

    def git(self, repo, *args):
        """Read-only git in one repo. core.fsmonitor off so a cloned repo's config can't start a program."""
        return self.run(["git", "-c", "core.fsmonitor=false", "--no-optional-locks", "-C", str(repo), *args], timeout=10)

    def temp_dir(self):
        import tempfile
        return Path(tempfile.gettempdir())

    def old_files(self, folder, older_than_days, budget_seconds=10.0):
        """[(path, size)] of plain files under `folder` not modified for N days. Never follows links."""
        cutoff, end = time.time() - older_than_days * 86400, time.time() + budget_seconds
        found, stack = [], [str(folder)]
        while stack and time.time() < end:
            current = stack.pop()
            try:
                with os.scandir(current) as it:
                    for entry in it:
                        try:
                            if entry.is_symlink():
                                continue
                            if entry.is_dir(follow_symlinks=False):
                                stack.append(entry.path)
                            elif entry.is_file(follow_symlinks=False):
                                st = entry.stat(follow_symlinks=False)
                                if st.st_mtime < cutoff:
                                    found.append((entry.path, st.st_size))
                        except OSError:
                            pass
            except OSError:
                pass
        return found

    def delete_file(self, path):
        try:
            os.remove(path)
            return True
        except OSError:  # in use or no permission: skip it
            return False

    def open_folder(self, path):
        if hasattr(os, "startfile"):
            os.startfile(str(path))  # opens the folder in Explorer
        else:
            subprocess.Popen(["xdg-open", str(path)], creationflags=NO_WINDOW)
