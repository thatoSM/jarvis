"""Health checks and plain-English text built from a snapshot. Pure functions: no PC access, so they are easy to test.
A check is (level, message). Levels: "bad" (fix soon), "warn" (worth knowing), "info"."""
from . import scanner as scanmod

GB = 1024 ** 3
LOW_DISK_GB, VERY_LOW_DISK_GB, LOW_DISK_PERCENT = 15, 5, 10
GPU_WARN_C, GPU_BAD_C = 80, 88  # the 80 C warning is the PC rule for the airflow-limited case
CPU_WARN_C = 85
RAM_WARN, RAM_BAD = 85, 95
MANY_STARTUP = 15


def _gb(n):
    return f"{n / GB:.0f}" if n >= 10 * GB else f"{n / GB:.1f}"


def health(snapshot):
    data, errors = snapshot["data"], snapshot["errors"]
    out = []
    for d in data.get("disks", {}).get("items", []):
        free_gb = d["free"] / GB
        name = d["mount"].rstrip("\\/") or d["mount"]
        if free_gb < VERY_LOW_DISK_GB:
            out.append(("bad", f"drive {name} is almost full, only {_gb(d['free'])} gigabytes free"))
        elif free_gb < LOW_DISK_GB or d["free_percent"] < LOW_DISK_PERCENT:
            out.append(("warn", f"drive {name} is getting full, {_gb(d['free'])} gigabytes free"))
    mem = data.get("memory")
    if mem:
        if mem["percent"] >= RAM_BAD:
            out.append(("bad", f"memory is {mem['percent']:.0f} percent used"))
        elif mem["percent"] >= RAM_WARN:
            out.append(("warn", f"memory is {mem['percent']:.0f} percent used"))
    gpu = data.get("gpu", {})
    for g in gpu.get("gpus", []):
        if g["temp_c"] >= GPU_BAD_C:
            out.append(("bad", f"the graphics card is very hot at {g['temp_c']:.0f} degrees"))
        elif g["temp_c"] >= GPU_WARN_C:
            out.append(("warn", f"the graphics card is hot at {g['temp_c']:.0f} degrees"))
        if g["vram_total_mb"] and g["vram_used_mb"] / g["vram_total_mb"] > 0.9:
            out.append(("warn", f"graphics memory is nearly full, {g['vram_used_mb']:.0f} of {g['vram_total_mb']:.0f} megabytes"))
    temp = data.get("temperatures", {})
    if temp.get("available") and temp["cpu_c"] >= CPU_WARN_C:
        out.append(("warn", f"the processor is hot at {temp['cpu_c']:.0f} degrees"))
    net = data.get("network")
    if net is not None:
        if not net["internet"]:
            out.append(("warn", "there is no internet, so Gemini, web search and StudyStash are offline and I am using local answers only"))
        elif not net["gemini"]:
            out.append(("warn", "the internet works but Gemini cannot be reached, so I am using the local model"))
    tools = data.get("tools")
    if tools:
        ol = tools["ollama"]
        if not ol["running"]:
            out.append(("warn", "Ollama is not running, so I have no offline brain if the internet drops"))
        elif not ol["has_wanted_model"]:
            out.append(("warn", f"Ollama is running but {ol['wanted_model']} is not downloaded"))
    start = data.get("startup")
    if start and start["enabled_count"] > MANY_STARTUP:
        out.append(("info", f"{start['enabled_count']} programs start with Windows, which slows the login"))
    repos = data.get("repos", {}).get("items", [])
    dirty = [r["name"] for r in repos if r["dirty"]]
    unpushed = [r["name"] for r in repos if r["ahead"]]
    if dirty:
        out.append(("info", f"{len(dirty)} of your {len(repos)} projects {'has' if len(dirty) == 1 else 'have'} uncommitted changes"))
    if unpushed:
        out.append(("info", f"{len(unpushed)} {'project has' if len(unpushed) == 1 else 'projects have'} commits that are not pushed yet"))
    for name, text in sorted(errors.items()):
        out.append(("info", f"I could not read the {name} information"))
    rank = {"bad": 0, "warn": 1, "info": 2}
    return sorted(out, key=lambda c: rank[c[0]])


URGENT_DISK_GB, URGENT_GPU_C = 10, 80  # the only things worth interrupting your day for


def urgent(snapshot, watch_services=()):
    """Only what needs you NOW: a drive under 10 GB free, the graphics card over 80 degrees, or a service that is down
    (Ollama, plus any Windows service named in `watch_services`). Everything else waits until you ask "system status"."""
    data, out = snapshot["data"], []
    for d in data.get("disks", {}).get("items", []):
        if d["free"] / GB < URGENT_DISK_GB:
            name = d["mount"].rstrip("\\/") or d["mount"]
            out.append(f"drive {name} has only {_gb(d['free'])} gigabytes free")
    for g in data.get("gpu", {}).get("gpus", []):
        if g["temp_c"] > URGENT_GPU_C:  # strictly over: exactly 80 is the warning line shown in "system status"
            out.append(f"the graphics card is at {g['temp_c']:.0f} degrees")
    tools = data.get("tools")
    if tools and not tools["ollama"]["running"]:
        out.append("Ollama is not running")
    wanted = {w.strip().lower() for w in watch_services if w.strip()}
    if wanted:
        for s in data.get("services", {}).get("items", []):
            if s["name"].lower() in wanted and s["status"] != "running":
                out.append(f"the {s['name']} service is down")
    return out


def urgent_summary(snapshot, watch_services=()):
    """One short spoken line, or None when nothing is urgent (then Jarvis says nothing at startup)."""
    items = urgent(snapshot, watch_services)
    if not items:
        return None
    return "Heads up: " + "; ".join(items[:3]) + ("." if len(items) <= 3 else f"; plus {len(items) - 3} more.") + " Say system status for more."


def spoken_summary(snapshot, now=None):
    """A short summary for the voice: problems first, then the good news in one sentence."""
    data = snapshot["data"]
    checks = health(snapshot)
    problems = [m for lvl, m in checks if lvl in ("bad", "warn")]
    notes = [m for lvl, m in checks if lvl == "info"]
    parts = ["Quick system check."]
    if problems:
        shown = problems[:3]
        parts.append(("One thing needs attention: " if len(problems) == 1 else f"{len(problems)} things need attention: ") + "; ".join(shown) + ".")
        if len(problems) > 3:
            parts.append(f"Plus {len(problems) - 3} more.")
    else:
        parts.append("Everything looks healthy.")
    facts = []
    if "memory" in data:
        facts.append(f"memory is {data['memory']['percent']:.0f} percent used")
    if "network" in data:
        facts.append("the internet is up" if data["network"]["internet"] else "you are offline")
    tools = data.get("tools")
    if tools:
        facts.append("Ollama is running" if tools["ollama"]["running"] else "Ollama is off")
    if facts:
        sentence = ", ".join(facts)
        parts.append(sentence[0].upper() + sentence[1:] + ".")
    if notes:
        parts.append(notes[0][0].upper() + notes[0][1:] + ".")
    parts.append("Ask me for details, like disks, startup programs or projects.")
    return " ".join(parts)


def _more(items, shown, label):
    return f"... and {len(items) - shown} more {label}" if len(items) > shown else ""


def details(snapshot, topic, query="", limit=12):
    """Text answer for one topic ('apps', 'services', ...) from the snapshot. `query` filters by a word in the name."""
    data, topic, query = snapshot["data"], topic.strip().lower(), query.strip().lower()
    age = f"(scanned {scanmod.age_text(snapshot)})"
    if topic in ("health", "problems", "summary", "overview", ""):
        lines = [f"[{lvl}] {m}" for lvl, m in health(snapshot)] or ["No problems found."]
        return " ".join(lines) + " " + age
    if topic in snapshot["errors"]:
        return f"I could not read {topic}: {snapshot['errors'][topic]} {age}"
    topic = {"app": "apps", "programs": "apps", "installed": "apps", "service": "services", "startup items": "startup", "drives": "disks",
             "disk": "disks", "drive": "disks", "storage": "disks", "ram": "memory", "processes": "memory", "cpu": "temperatures",
             "temperature": "temperatures", "temps": "temperatures", "graphics": "gpu", "vram": "gpu", "internet": "network",
             "wifi": "network", "python": "tools", "ollama": "tools", "wsl": "tools", "git": "tools", "projects": "repos",
             "repositories": "repos", "repo": "repos"}.get(topic, topic)
    if topic not in data:
        return "Topics I can report: health, apps, services, startup, disks, memory, gpu, temperatures, network, tools, repos."
    d = data[topic]
    match = (lambda text: query in text.lower()) if query else (lambda text: True)
    if topic == "apps":
        if not d["available"]:
            return "Installed apps are only listed on Windows."
        items = [a for a in d["items"] if match(a["name"])]
        names = [f"{a['name']} {a['version']}".strip() for a in items[:limit]]
        return f"{len(items)} of {d['count']} installed apps match: " + "; ".join(names) + " " + _more(items, limit, "apps") + " " + age
    if topic == "services":
        if not d["available"]:
            return "Windows services are only listed on Windows."
        items = [s for s in d["items"] if match(s["name"] + " " + s["display"])]
        shown = [f"{s['display']} ({s['status']})" for s in items[:limit]]
        extra = f" {len(d['auto_stopped'])} services set to start automatically are stopped right now (many are normal)." if not query else ""
        return f"{d['running']} of {d['count']} services are running. " + ("Matching: " + "; ".join(shown) if query else "") + extra + " " + age
    if topic == "startup":
        if not d["available"]:
            return "Startup items are only listed on Windows."
        items = [e for e in d["items"] if match(e["name"])]
        shown = [f"{e['name']} ({'on' if e['enabled'] else 'off'}, {e['scope']})" for e in items[:limit]]
        tasks = [t for t in d["logon_tasks"] if match(t)][:8]
        return (f"{d['enabled_count']} startup programs are on. " + "; ".join(shown) + " " + _more(items, limit, "items")
                + (" Logon tasks: " + "; ".join(tasks) + "." if tasks else "") + " " + age)
    if topic == "disks":
        return " ".join(f"Drive {x['mount']} has {_gb(x['free'])} of {_gb(x['total'])} gigabytes free ({x['free_percent']:.0f} percent)." for x in d["items"]) + " " + age
    if topic == "memory":
        top = [f"{p['name']} {p['rss'] / 1024 ** 2:.0f} MB" + (f" x{p['count']}" if p["count"] > 1 else "") for p in d["top"] if match(p["name"])][:limit]
        return (f"Memory {_gb(d['used'])} of {_gb(d['total'])} gigabytes used ({d['percent']:.0f} percent), processor {d['cpu']['percent']:.0f} percent busy. "
                "Biggest programs: " + "; ".join(top) + " " + age)
    if topic == "gpu":
        if not d["available"]:
            return f"No graphics card information: {d['reason']}. {age}"
        return " ".join(f"{g['name']}: {g['temp_c']:.0f} degrees, memory {g['vram_used_mb']:.0f} of {g['vram_total_mb']:.0f} MB, {g['util_percent']:.0f} percent busy. "
                        "Temperature is accurate to about 1 to 2 degrees." for g in d["gpus"]) + " " + age
    if topic == "temperatures":
        gpu = data.get("gpu", {})
        gtext = ("Graphics card " + ", ".join(f"{g['temp_c']:.0f} degrees" for g in gpu["gpus"]) + ". ") if gpu.get("available") else ""
        if not d["available"]:
            return f"{gtext}Processor temperature unavailable: {d['reason']} {age}"
        return f"{gtext}Processor {d['cpu_c']:.0f} degrees, give or take {d['error_c']} (source: {d['source']}). {age}"
    if topic == "network":
        nets = ", ".join(f"{i['name']} {i['ip']}" for i in d["interfaces"]) or "no active network adapter"
        wifi = f" Wi-Fi {d['wifi'].get('ssid', '')}, signal {d['wifi'].get('signal', 'unknown')}." if d["wifi"] else ""
        return (f"Network: {nets}.{wifi} Internet {'reachable' if d['internet'] else 'NOT reachable'}, "
                f"Gemini {'reachable' if d['gemini'] else 'NOT reachable'}. {age}")
    if topic == "tools":
        py, ol, wsl, git = d["python"], d["ollama"], d["wsl"], d["git"]
        loaded = ", ".join(f"{m['name']} using {m['vram_mb']} MB of video memory" for m in ol["loaded"]) or "no model loaded right now"
        ollama = (f"Ollama running with {len(ol['installed'])} models ({', '.join(ol['installed'][:6])}); {loaded}." if ol["running"]
                  else "Ollama is not running.")
        wsl_text = ("WSL: " + ", ".join(f"{x['name']} {x['state']} v{x['version']}" for x in wsl["distros"]) + ".") if wsl["distros"] else (
            "WSL is installed but has no distributions." if wsl["installed"] else "WSL is not installed.")
        return (f"Python {py['version']}{' in the Jarvis venv' if py['in_venv'] else ''}. {ollama} {wsl_text} "
                f"{'Git ' + git['version'] if git['installed'] else 'Git is not installed.'} {age}")
    if topic == "repos":
        items = [r for r in d["items"] if match(r["name"])]
        if not items:
            return f"No git projects found{' matching ' + query if query else ''}. {age}"
        lines = []
        for r in items[:limit]:
            bits = [f"on {r['branch'] or '?'}"]
            bits.append(f"{r['dirty']} changed files" if r["dirty"] else "clean")
            if r["ahead"]:
                bits.append(f"{r['ahead']} unpushed")
            if r["behind"]:
                bits.append(f"{r['behind']} behind")
            if not r["has_upstream"]:
                bits.append("no remote branch")
            lines.append(f"{r['name']} " + ", ".join(bits))
        return f"{len(items)} projects: " + "; ".join(lines) + " " + _more(items, limit, "projects") + " (ahead/behind is as of the last fetch) " + age
    return "Unknown topic."
