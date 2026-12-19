"""One small function per thing we look at. Each takes the Host (the real PC, or a fake in tests) and returns a plain
dict. Nothing here knows an app, service or folder name in advance: it all comes from asking the PC what it has."""
import os
import platform
import re
import sys
from pathlib import Path

GB = 1024 ** 3


def apps(host):
    entries = sorted(host.uninstall_entries(), key=lambda e: e["name"].lower())
    return {"available": host.windows, "count": len(entries), "items": entries}


def services(host):
    items = host.services()
    running = [s for s in items if s["status"] == "running"]
    return {"available": host.windows, "count": len(items), "running": len(running),
            "auto_stopped": [s["name"] for s in items if s["start"] == "automatic" and s["status"] == "stopped"],
            "items": items}


def startup(host):
    entries = host.startup_entries()
    return {"available": host.windows, "items": entries, "logon_tasks": host.logon_tasks(),
            "enabled_count": sum(1 for e in entries if e["enabled"])}


def disks(host):
    return {"items": [dict(d, used=d["total"] - d["free"], free_percent=round(d["free"] / d["total"] * 100, 1))
                      for d in host.disks() if d["total"] >= 2 * GB]}  # tiny read-only volumes are not "drives" you could fill


def memory(host):
    info = host.memory()
    by_name = {}
    for p in host.processes():
        slot = by_name.setdefault(p["name"], {"name": p["name"], "rss": 0, "count": 0, "mine": True})
        slot["rss"] += p["rss"]
        slot["count"] += 1
        slot["mine"] = slot["mine"] and p["mine"]
    top = sorted((s for s in by_name.values() if s["rss"] >= 1024 ** 2), key=lambda s: -s["rss"])[:15]
    info.update(cpu=host.cpu(), top=top)
    return info


def _lhm_temps(host):
    """LibreHardwareMonitor / OpenHardwareMonitor (free) publish sensors at localhost:8085 when their web server is on."""
    data = host.http_json("http://localhost:8085/data.json", timeout=1.0)
    found = {}

    def walk(node, path):
        text = node.get("Text", "")
        value = str(node.get("Value", ""))
        if value.endswith("°C") or value.endswith(" C"):
            try:
                found[f"{path} {text}".strip()] = float(re.findall(r"[-\d.,]+", value)[0].replace(",", "."))
            except (IndexError, ValueError):
                pass
        for child in node.get("Children", []) or []:
            walk(child, f"{path} {text}".strip() if node.get("Children") and text else path)
    if isinstance(data, dict):
        walk(data, "")
    return found


def gpu(host):
    if not host.which("nvidia-smi"):
        return {"available": False, "reason": "nvidia-smi not found (no NVIDIA driver)"}
    code, text = host.run(["nvidia-smi", "--query-gpu=name,temperature.gpu,memory.used,memory.total,utilization.gpu",
                           "--format=csv,noheader,nounits"])
    gpus = []
    for line in text.strip().splitlines() if code == 0 else []:
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 5:
            try:
                gpus.append({"name": parts[0], "temp_c": float(parts[1]), "vram_used_mb": float(parts[2]),
                             "vram_total_mb": float(parts[3]), "util_percent": float(parts[4])})
            except ValueError:
                pass
    if not gpus:
        return {"available": False, "reason": "nvidia-smi gave no readable answer"}
    return {"available": True, "gpus": gpus}


def temperatures(host):
    """CPU temperature. Windows does not publish one to normal programs, so this tries three honest sources."""
    readings = host.sensors()
    source = "system sensors" if readings else ""
    if not readings:
        readings = _lhm_temps(host)
        source = "LibreHardwareMonitor web server" if readings else ""
    if not readings:
        return {"available": False,
                "reason": "Windows does not show CPU temperature to normal programs. Free fix: run LibreHardwareMonitor "
                          "with Options > Remote Web Server on, and Jarvis will find it."}
    cpu = {k: v for k, v in readings.items() if re.search(r"cpu|core|package|tctl|tdie", k, re.I)} or readings
    return {"available": True, "source": source, "cpu_c": max(cpu.values()), "readings": readings,
            "error_c": 3}  # consumer sensors are good to about +-3 C


def network(host):
    from .. import connectivity
    wifi = {}
    if host.windows:
        code, text = host.run(["netsh", "wlan", "show", "interfaces"])
        for key in ("SSID", "Signal"):
            m = re.search(rf"^\s*{key}\s*:\s*(.+)$", text, re.M) if code == 0 else None
            if m:
                wifi[key.lower()] = m.group(1).strip()
    return {"interfaces": host.interfaces(), "wifi": wifi,
            "internet": host.tcp("1.1.1.1", 443),
            "gemini": host.tcp(connectivity.GEMINI_HOST, 443, timeout=2.0)}


def tools(host, ollama_url, ollama_model):
    py = {"version": platform.python_version(), "executable": sys.executable,
          "in_venv": sys.prefix != getattr(sys, "base_prefix", sys.prefix)}
    base = ollama_url.rstrip("/")
    tags = host.http_json(base + "/api/tags")
    loaded = host.http_json(base + "/api/ps") if tags is not None else None
    ollama = {"running": tags is not None, "url": ollama_url, "wanted_model": ollama_model,
              "installed": [m.get("name") for m in (tags or {}).get("models", [])],
              "loaded": [{"name": m.get("name"), "vram_mb": round(m.get("size_vram", 0) / 1024 ** 2)} for m in (loaded or {}).get("models", [])]}
    ollama["has_wanted_model"] = ollama_model in ollama["installed"] or f"{ollama_model}:latest" in ollama["installed"]
    wsl = {"installed": bool(host.which("wsl")), "distros": []}
    if wsl["installed"]:
        code, text = host.run(["wsl.exe", "-l", "-v"], timeout=10, encoding="utf-16-le")  # wsl prints UTF-16
        for line in text.replace("\x00", "").splitlines()[1:]:
            parts = line.replace("*", " ").split()
            if len(parts) >= 3:
                wsl["distros"].append({"name": parts[0], "state": parts[1], "version": parts[2]})
    code, text = host.run(["git", "--version"]) if host.which("git") else (1, "")
    return {"python": py, "ollama": ollama, "wsl": wsl, "git": {"installed": code == 0, "version": text.strip()}}


def repos(host, roots):
    found = []
    for path in host.find_git_repos(roots):
        info = {"name": Path(path).name, "path": path, "branch": "", "dirty": 0, "ahead": 0, "behind": 0, "has_upstream": False, "last_commit": None}
        code, text = host.git(path, "status", "--porcelain=v2", "--branch")
        if code != 0:
            info["error"] = "git status failed"
            found.append(info)
            continue
        for line in text.splitlines():
            if line.startswith("# branch.head "):
                info["branch"] = line.split(" ", 2)[2]
            elif line.startswith("# branch.upstream"):
                info["has_upstream"] = True
            elif line.startswith("# branch.ab "):
                a, b = re.findall(r"[+-](\d+)", line)[:2]
                info["ahead"], info["behind"] = int(a), int(b)
            elif line and line[0] in "12u?":
                info["dirty"] += 1
        code, text = host.git(path, "log", "-1", "--format=%ct")
        if code == 0 and text.strip().isdigit():
            info["last_commit"] = int(text.strip())
        found.append(info)
    return {"items": found}  # the `git status` above reads local state only: no fetch, so it works offline (ahead/behind = as of the last fetch)


def default_repo_roots(jarvis_root):
    """Where to look for projects, found from the PC itself: the folder that holds Jarvis, your home folder and the usual
    document folders under it. No project name is written anywhere in this program."""
    home = Path.home()
    roots = [Path(jarvis_root).parent, home]
    roots += [home / sub for sub in ("Documents", "Desktop", "source", "Projects", "dev", "code", "OneDrive")]
    extra = os.getenv("DASHBOARD_REPO_ROOTS", "")  # optional: folders separated by ; in .env
    roots += [Path(p) for p in extra.split(";") if p.strip()]
    unique, seen = [], set()
    for r in roots:
        key = str(r).lower()
        if key not in seen and r.is_dir():
            seen.add(key)
            unique.append(str(r))
    return unique
